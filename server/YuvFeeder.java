package com.genymobile.scrcpy.video;

import com.genymobile.scrcpy.model.Size;
import com.genymobile.scrcpy.opengl.GLUtils;
import com.genymobile.scrcpy.util.Ln;

import android.annotation.TargetApi;
import android.graphics.SurfaceTexture;
import android.media.Image;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.opengl.EGL14;
import android.opengl.EGLConfig;
import android.opengl.EGLContext;
import android.opengl.EGLDisplay;
import android.opengl.EGLSurface;
import android.opengl.GLES11Ext;
import android.opengl.GLES30;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.view.Surface;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

/**
 * Added by Telora (not part of scrcpy).
 * <p>
 * Some encoders (MediaTek MT8696, Google TV Streamer) convert the RGB frames of their input surface to YUV on the CPU,
 * which takes 140 ms per 1080p frame. This class receives the captured frames instead, converts them to NV12 on the GPU
 * and gives the encoder YUV buffers, which skips that conversion.
 * <p>
 * Two threads work as a pipeline: "yuv-gl" draws and starts an asynchronous readback, "yuv-copy" waits for it and fills
 * the encoder input.
 */
@TargetApi(29)
final class YuvFeeder {

    private static final int SLOTS = 3;
    // Frames between capture and encoder output. More would only add delay.
    private static final int MAX_IN_FLIGHT = 3;
    // Same purpose as KEY_REPEAT_PREVIOUS_FRAME_AFTER: show the first frame and sharpen a still picture
    private static final int REPEAT_DELAY_MS = 100;
    private static final int MAX_REPEATS = 10;
    private static final int EGL_OPENGL_ES3_BIT = 0x40;

    private static final String VERTEX_SHADER = "#version 300 es\n"
            + "in vec2 pos;\n"
            + "void main() { gl_Position = vec4(pos, 0.0, 1.0); }\n";

    // Each output pixel packs 4 bytes of NV12: "size.y" rows of Y, then "size.y / 2" rows of interleaved U and V (BT.709, limited range)
    private static final String FRAGMENT_SHADER = "#version 300 es\n"
            + "#extension GL_OES_EGL_image_external_essl3 : require\n"
            + "precision highp float;\n"
            + "uniform samplerExternalOES tex;\n"
            + "uniform mat4 matrix;\n"
            + "uniform vec2 size;\n"
            + "out vec4 color;\n"
            + "vec3 rgb(float x, float y) { return texture(tex, (matrix * vec4(x / size.x, 1.0 - y / size.y, 0.0, 1.0)).xy).rgb; }\n"
            + "float luma(vec3 c) { return dot(c, vec3(0.1826, 0.6142, 0.0620)) + 0.0627; }\n"
            + "vec2 chroma(vec3 c) { return vec2(dot(c, vec3(-0.1006, -0.3386, 0.4392)), dot(c, vec3(0.4392, -0.3989, -0.0403))) + 0.502; }\n"
            + "void main() {\n"
            + "    float x = floor(gl_FragCoord.x) * 4.0;\n"
            + "    float y = floor(gl_FragCoord.y);\n"
            + "    if (y < size.y) {\n"
            + "        y += 0.5;\n"
            + "        color = vec4(luma(rgb(x + 0.5, y)), luma(rgb(x + 1.5, y)), luma(rgb(x + 2.5, y)), luma(rgb(x + 3.5, y)));\n"
            + "    } else {\n"
            + "        y = (y - size.y) * 2.0 + 1.0;\n"
            + "        color = vec4(chroma(rgb(x + 1.0, y)), chroma(rgb(x + 3.0, y)));\n"
            + "    }\n"
            + "}\n";

    private static final class Slot {
        private int pbo;
        private long fence;
        private long ptsUs;
    }

    private final MediaCodec codec;
    private final int width;
    private final int height;
    private final long minIntervalNs;

    private final Semaphore newFrames = new Semaphore(0);
    private final Semaphore inFlight = new Semaphore(MAX_IN_FLIGHT);
    private final ArrayBlockingQueue<Slot> free = new ArrayBlockingQueue<>(SLOTS);
    private final ArrayBlockingQueue<Slot> filled = new ArrayBlockingQueue<>(SLOTS);
    private final CountDownLatch ready = new CountDownLatch(1);

    private EGLDisplay display;
    private EGLConfig config;
    private EGLContext glContext;
    private SurfaceTexture surfaceTexture;
    private Surface inputSurface;

    private HandlerThread listenerThread;
    private Thread glThread;
    private Thread copyThread;

    private volatile boolean ended;
    private volatile Throwable failure;

    YuvFeeder(MediaCodec codec, Size size, float maxFps) {
        this.codec = codec;
        this.width = size.getWidth();
        this.height = size.getHeight();
        // The display does not refresh faster than 60 fps: no need to pace it
        this.minIntervalNs = maxFps > 0 && maxFps < 60 ? (long) (1e9 / maxFps) : 0;
    }

    static boolean isSupported(Size size) {
        return Build.VERSION.SDK_INT >= 29 && size.getWidth() % 4 == 0 && size.getHeight() % 2 == 0;
    }

    static MediaFormat adaptFormat(MediaFormat surfaceFormat) {
        MediaFormat format = new MediaFormat(surfaceFormat);
        format.setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420SemiPlanar);
        format.setInteger(MediaFormat.KEY_COLOR_RANGE, MediaFormat.COLOR_RANGE_LIMITED);
        format.setInteger(MediaFormat.KEY_COLOR_STANDARD, MediaFormat.COLOR_STANDARD_BT709);
        format.setInteger(MediaFormat.KEY_COLOR_TRANSFER, MediaFormat.COLOR_TRANSFER_SDR_VIDEO);
        // Only valid with an input surface
        format.removeKey(MediaFormat.KEY_REPEAT_PREVIOUS_FRAME_AFTER);
        format.removeKey("max-fps-to-encoder");
        return format;
    }

    /** Must be called once the codec is started. Returns the surface to capture to. */
    Surface start() throws IOException {
        listenerThread = new HandlerThread("yuv-listener");
        listenerThread.start();
        glThread = new Thread(() -> runGuarded(this::runGl), "yuv-gl");
        glThread.start();
        try {
            ready.await();
        } catch (InterruptedException e) {
            throw new IOException(e);
        }
        if (failure != null) {
            throw new IOException("GPU conversion not available", failure);
        }
        copyThread = new Thread(() -> runGuarded(this::runCopy), "yuv-copy");
        copyThread.start();
        return inputSurface;
    }

    /** Makes the encoder output an end of stream, like MediaCodec.signalEndOfInputStream() with an input surface. */
    void signalEnd() {
        ended = true;
    }

    void onFrameEncoded() {
        if (inFlight.availablePermits() < MAX_IN_FLIGHT) {
            inFlight.release();
        }
    }

    boolean hasFailed() {
        return failure != null;
    }

    void stop() {
        ended = true;
        join(copyThread);
        join(glThread);
        if (listenerThread != null) {
            listenerThread.quitSafely();
        }
    }

    private static void join(Thread thread) {
        if (thread != null) {
            try {
                thread.join();
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
    }

    private interface Task {
        void run() throws Exception;
    }

    private void runGuarded(Task task) {
        try {
            task.run();
        } catch (Throwable t) {
            Ln.w("GPU conversion failed: " + t);
            failure = t;
            ended = true;
        } finally {
            ready.countDown();
        }
    }

    private EGLSurface makeCurrent(EGLContext context) {
        int[] attributes = {EGL14.EGL_WIDTH, 1, EGL14.EGL_HEIGHT, 1, EGL14.EGL_NONE};
        EGLSurface surface = EGL14.eglCreatePbufferSurface(display, config, attributes, 0);
        check(EGL14.eglMakeCurrent(display, surface, surface, context), "eglMakeCurrent");
        return surface;
    }

    private EGLContext createContext(EGLContext shared) {
        int[] attributes = {EGL14.EGL_CONTEXT_CLIENT_VERSION, 3, EGL14.EGL_NONE};
        EGLContext context = EGL14.eglCreateContext(display, config, shared, attributes, 0);
        check(context != null && context != EGL14.EGL_NO_CONTEXT, "eglCreateContext");
        return context;
    }

    private void destroy(EGLContext context, EGLSurface surface) {
        EGL14.eglMakeCurrent(display, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_SURFACE, EGL14.EGL_NO_CONTEXT);
        EGL14.eglDestroySurface(display, surface);
        EGL14.eglDestroyContext(display, context);
        EGL14.eglReleaseThread();
    }

    private static void check(boolean condition, String what) {
        if (!condition) {
            throw new IllegalStateException(what + " failed, EGL 0x" + Integer.toHexString(EGL14.eglGetError()));
        }
    }

    private static void checkGl(String what) {
        int error = GLES30.glGetError();
        if (error != GLES30.GL_NO_ERROR) {
            throw new IllegalStateException(what + " failed, GL 0x" + Integer.toHexString(error));
        }
    }

    private void runGl() throws Exception {
        display = EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
        int[] version = new int[2];
        check(EGL14.eglInitialize(display, version, 0, version, 1), "eglInitialize");
        // @formatter:off
        int[] attributes = {
                EGL14.EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT,
                EGL14.EGL_SURFACE_TYPE, EGL14.EGL_PBUFFER_BIT,
                EGL14.EGL_RED_SIZE, 8,
                EGL14.EGL_GREEN_SIZE, 8,
                EGL14.EGL_BLUE_SIZE, 8,
                EGL14.EGL_NONE
        };
        // @formatter:on
        EGLConfig[] configs = new EGLConfig[1];
        int[] count = new int[1];
        check(EGL14.eglChooseConfig(display, attributes, 0, configs, 0, 1, count, 0) && count[0] > 0, "eglChooseConfig");
        config = configs[0];
        glContext = createContext(EGL14.EGL_NO_CONTEXT);
        EGLSurface eglSurface = makeCurrent(glContext);
        try {
            convertFrames();
        } finally {
            if (surfaceTexture != null) {
                surfaceTexture.release();
                inputSurface.release();
            }
            destroy(glContext, eglSurface);
        }
    }

    private void convertFrames() throws InterruptedException {
        int program = GLUtils.createProgram(VERTEX_SHADER, FRAGMENT_SHADER);
        check(program != 0, "createProgram");
        GLES30.glUseProgram(program);

        int[] ids = new int[SLOTS];
        GLES30.glGenTextures(2, ids, 0);
        int inputTexture = ids[0];
        int outputTexture = ids[1];
        int outputWidth = width / 4;
        int outputHeight = height * 3 / 2;
        GLES30.glActiveTexture(GLES30.GL_TEXTURE1);
        GLES30.glBindTexture(GLES30.GL_TEXTURE_2D, outputTexture);
        GLES30.glTexStorage2D(GLES30.GL_TEXTURE_2D, 1, GLES30.GL_RGBA8, outputWidth, outputHeight);
        GLES30.glGenFramebuffers(1, ids, 0);
        GLES30.glBindFramebuffer(GLES30.GL_FRAMEBUFFER, ids[0]);
        GLES30.glFramebufferTexture2D(GLES30.GL_FRAMEBUFFER, GLES30.GL_COLOR_ATTACHMENT0, GLES30.GL_TEXTURE_2D, outputTexture, 0);
        GLES30.glActiveTexture(GLES30.GL_TEXTURE0);
        GLES30.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, inputTexture);
        GLES30.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES30.GL_TEXTURE_MIN_FILTER, GLES30.GL_LINEAR);
        GLES30.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES30.GL_TEXTURE_MAG_FILTER, GLES30.GL_LINEAR);
        GLES30.glViewport(0, 0, outputWidth, outputHeight);

        int position = GLES30.glGetAttribLocation(program, "pos");
        GLES30.glEnableVertexAttribArray(position);
        GLES30.glVertexAttribPointer(position, 2, GLES30.GL_FLOAT, false, 0, GLUtils.createFloatBuffer(new float[]{-1, -1, 1, -1, -1, 1, 1, 1}));
        GLES30.glUniform1i(GLES30.glGetUniformLocation(program, "tex"), 0);
        GLES30.glUniform2f(GLES30.glGetUniformLocation(program, "size"), width, height);
        int matrixLocation = GLES30.glGetUniformLocation(program, "matrix");

        GLES30.glGenBuffers(SLOTS, ids, 0);
        for (int i = 0; i < SLOTS; ++i) {
            Slot slot = new Slot();
            slot.pbo = ids[i];
            GLES30.glBindBuffer(GLES30.GL_PIXEL_PACK_BUFFER, slot.pbo);
            GLES30.glBufferData(GLES30.GL_PIXEL_PACK_BUFFER, outputWidth * 4 * outputHeight, null, GLES30.GL_STREAM_READ);
            free.add(slot);
        }
        checkGl("GL setup");

        surfaceTexture = new SurfaceTexture(inputTexture);
        surfaceTexture.setDefaultBufferSize(width, height);
        surfaceTexture.setOnFrameAvailableListener(texture -> newFrames.release(), new Handler(listenerThread.getLooper()));
        inputSurface = new Surface(surfaceTexture);
        ready.countDown();

        float[] matrix = new float[16];
        boolean hasFrame = false;
        int repeats = 0;
        long lastNs = 0;
        long lastPtsUs = 0;
        while (!ended) {
            boolean isNew = newFrames.tryAcquire(REPEAT_DELAY_MS, TimeUnit.MILLISECONDS);
            if (!isNew && (!hasFrame || repeats >= MAX_REPEATS)) {
                continue;
            }
            // Wait for the encoder before taking the picture, so that the picture is as recent as possible.
            // The timeout covers encoders which drop frames: their output never comes.
            inFlight.tryAcquire(REPEAT_DELAY_MS, TimeUnit.MILLISECONDS);
            long waitNs = lastNs + minIntervalNs - System.nanoTime();
            if (waitNs > 0) {
                TimeUnit.NANOSECONDS.sleep(waitNs);
            }
            Slot slot = null;
            while (slot == null && !ended) {
                slot = free.poll(REPEAT_DELAY_MS, TimeUnit.MILLISECONDS);
            }
            if (slot == null) {
                break;
            }

            lastNs = System.nanoTime();
            if (isNew) {
                // Skip the frames that are already outdated
                for (int i = newFrames.drainPermits(); i >= 0; --i) {
                    surfaceTexture.updateTexImage();
                }
                surfaceTexture.getTransformMatrix(matrix);
                hasFrame = true;
                repeats = 0;
            } else {
                ++repeats;
            }
            lastPtsUs = Math.max(lastPtsUs + 1, lastNs / 1000);
            slot.ptsUs = lastPtsUs;

            GLES30.glUniformMatrix4fv(matrixLocation, 1, false, matrix, 0);
            GLES30.glDrawArrays(GLES30.GL_TRIANGLE_STRIP, 0, 4);
            GLES30.glBindBuffer(GLES30.GL_PIXEL_PACK_BUFFER, slot.pbo);
            GLES30.glReadPixels(0, 0, outputWidth, outputHeight, GLES30.GL_RGBA, GLES30.GL_UNSIGNED_BYTE, 0);
            slot.fence = GLES30.glFenceSync(GLES30.GL_SYNC_GPU_COMMANDS_COMPLETE, 0);
            GLES30.glFlush();
            checkGl("GL draw");
            filled.add(slot);
        }
    }

    private void runCopy() throws Exception {
        EGLContext context = createContext(glContext);
        EGLSurface eglSurface = makeCurrent(context);
        try {
            while (!ended) {
                Slot slot = filled.poll(20, TimeUnit.MILLISECONDS);
                if (slot != null) {
                    copy(slot);
                    free.add(slot);
                }
            }
        } finally {
            try {
                queueEndOfStream();
            } finally {
                destroy(context, eglSurface);
            }
        }
    }

    private void copy(Slot slot) {
        GLES30.glClientWaitSync(slot.fence, 0, TimeUnit.SECONDS.toNanos(1));
        GLES30.glDeleteSync(slot.fence);

        int index = -1;
        while (index < 0) {
            if (ended) {
                return;
            }
            index = codec.dequeueInputBuffer(20_000);
        }

        int size = width * height * 3 / 2;
        GLES30.glBindBuffer(GLES30.GL_PIXEL_PACK_BUFFER, slot.pbo);
        ByteBuffer source = (ByteBuffer) GLES30.glMapBufferRange(GLES30.GL_PIXEL_PACK_BUFFER, 0, size, GLES30.GL_MAP_READ_BIT);
        check(source != null, "glMapBufferRange");
        Image image = codec.getInputImage(index);
        check(image != null, "getInputImage");
        Image.Plane[] planes = image.getPlanes();
        check(planes[1].getPixelStride() == 2, "NV12 input");
        copyPlane(source, 0, planes[0].getBuffer(), planes[0].getRowStride(), height);
        copyPlane(source, width * height, planes[1].getBuffer(), planes[1].getRowStride(), height / 2);
        GLES30.glUnmapBuffer(GLES30.GL_PIXEL_PACK_BUFFER);
        codec.queueInputBuffer(index, 0, size, slot.ptsUs, 0);
    }

    private void copyPlane(ByteBuffer source, int offset, ByteBuffer target, int stride, int rows) {
        if (stride == width) {
            // The U plane of NV12 does not include the very last V byte
            source.limit(offset + Math.min(width * rows, target.remaining())).position(offset);
            target.put(source);
            return;
        }
        for (int row = 0; row < rows; ++row) {
            target.position(row * stride);
            int start = offset + row * width;
            source.limit(start + Math.min(width, target.remaining())).position(start);
            target.put(source);
        }
    }

    private void queueEndOfStream() {
        // The encoder thread is blocked until it receives the end of stream, so insist
        for (int attempt = 0; attempt < 100; ++attempt) {
            int index = codec.dequeueInputBuffer(20_000);
            if (index >= 0) {
                codec.queueInputBuffer(index, 0, 0, System.nanoTime() / 1000, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                return;
            }
        }
        Ln.w("Could not signal the end of the video stream");
    }
}
