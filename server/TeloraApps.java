package com.genymobile.scrcpy;

import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.drawable.Drawable;
import android.os.Looper;
import android.util.Base64;

import java.io.ByteArrayOutputStream;
import java.util.HashSet;
import java.util.Set;

/**
 * Added by Telora (not part of scrcpy): prints the apps of the TV home screen, one per line:
 * component, name and picture (PNG, base64), separated by tabs.
 */
public final class TeloraApps {

    private static final int WIDTH = 240;
    private static final int HEIGHT = 135; // TV banners are 16:9

    private TeloraApps() {
        // not instantiable
    }

    @SuppressWarnings("deprecation")
    public static void main(String... args) {
        Looper.prepareMainLooper();
        Workarounds.apply();
        PackageManager pm = FakeContext.get().getPackageManager();
        Set<String> seen = new HashSet<>();
        print(pm, Intent.CATEGORY_LEANBACK_LAUNCHER, seen);
        if (pm.hasSystemFeature("amazon.hardware.fire_tv")) {
            print(pm, Intent.CATEGORY_LAUNCHER, seen); // the home screen of Fire TV shows these too
        }
        System.out.flush();
        System.exit(0); // some threads started by the framework would keep the process alive
    }

    private static void print(PackageManager pm, String category, Set<String> seen) {
        Intent intent = new Intent(Intent.ACTION_MAIN).addCategory(category);
        for (ResolveInfo info : pm.queryIntentActivities(intent, 0)) {
            ActivityInfo activity = info.activityInfo;
            if (category.equals(Intent.CATEGORY_LAUNCHER) && seen.contains(activity.packageName)) {
                continue;
            }
            seen.add(activity.packageName);
            String name = String.valueOf(info.loadLabel(pm)).replaceAll("\\s+", " ").trim();
            String picture = "";
            try {
                picture = encode(findPicture(pm, info));
            } catch (RuntimeException | OutOfMemoryError e) {
                System.err.println(activity.packageName + ": " + e);
            }
            System.out.println(activity.packageName + "/" + activity.name + "\t" + name + "\t" + picture);
        }
    }

    private static Drawable findPicture(PackageManager pm, ResolveInfo info) {
        Drawable banner = info.activityInfo.loadBanner(pm);
        return banner != null ? banner : info.loadIcon(pm);
    }

    private static String encode(Drawable picture) {
        int sourceWidth = Math.max(1, picture.getIntrinsicWidth());
        int sourceHeight = Math.max(1, picture.getIntrinsicHeight());
        // Icons keep their own shape, on a transparent background
        float scale = Math.min((float) WIDTH / sourceWidth, (float) HEIGHT / sourceHeight);
        int width = Math.max(1, Math.round(sourceWidth * scale));
        int height = Math.max(1, Math.round(sourceHeight * scale));
        Bitmap bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        picture.setBounds(0, 0, width, height);
        picture.draw(new Canvas(bitmap));
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        bitmap.compress(Bitmap.CompressFormat.PNG, 100, out);
        return Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP);
    }
}
