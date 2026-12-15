package com.genymobile.scrcpy;

import com.genymobile.scrcpy.control.KeyComposition;
import com.genymobile.scrcpy.device.Device;

import android.os.Looper;
import android.util.Base64;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;

import java.nio.charset.StandardCharsets;

/**
 * Added by Telora (not part of scrcpy): writes text on the TV. Arguments: "paste" or "keys", then the text in base64.
 * "paste" goes through the clipboard and needs a text field. "keys" types every character, for the apps that draw their
 * own keyboard. Prints how many characters could not be written.
 */
public final class TeloraText {

    private TeloraText() {
        // not instantiable
    }

    public static void main(String... args) throws InterruptedException {
        Looper.prepareMainLooper();
        Workarounds.apply();
        String text = new String(Base64.decode(args[1], Base64.DEFAULT), StandardCharsets.UTF_8);
        int lost = 0;
        if (args[0].equals("paste")) {
            Device.setClipboardText(text);
            Device.pressReleaseKeycode(KeyEvent.KEYCODE_PASTE, 0, Device.INJECT_MODE_WAIT_FOR_FINISH);
        } else {
            KeyCharacterMap map = KeyCharacterMap.load(KeyCharacterMap.VIRTUAL_KEYBOARD);
            for (char c : text.toCharArray()) {
                if (!type(map, c)) {
                    lost++;
                }
            }
        }
        System.out.println("lost=" + lost);
        System.out.flush();
        System.exit(0);
    }

    private static boolean type(KeyCharacterMap map, char c) {
        String decomposed = KeyComposition.decompose(c);
        KeyEvent[] events = map.getEvents(decomposed != null ? decomposed.toCharArray() : new char[]{c});
        if (events == null) {
            return false;
        }
        for (KeyEvent event : events) {
            if (!Device.injectEvent(event, 0, Device.INJECT_MODE_WAIT_FOR_FINISH)) {
                return false;
            }
        }
        return true;
    }
}
