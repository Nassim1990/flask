# My Day Planner — Android app

Android wrapper around the planner web app. The HTML lives in
`app/src/main/assets/index.html` and is shown full-screen in a WebView.

## Install the ready-made APK

`MyDayPlanner.apk` in this folder is a signed, installable build
(min Android 7.0 / API 24, target API 34).

1. Copy the APK to your phone (USB, Drive, email, etc.).
2. Open it and allow "install from unknown sources" when prompted.

The APK is signed with the standard Android debug key, which is fine for
side-loading. Replace `signingConfigs.debug` in `app/build.gradle` with your
own keystore before publishing to the Play Store.

## What the wrapper adds on top of the HTML preview

- Data (projects, tasks, meetings) is saved to `localStorage` so it survives
  closing the app.
- The Android back button closes dialogs / open projects / returns to the
  Projects tab before exiting the app.
- `alert()` / `confirm()` dialogs and the thumbnail image picker work.

## Build it yourself

Requirements: JDK 17+, Android SDK with platform 34 + build-tools 34.0.0.

```bash
echo "sdk.dir=/path/to/android-sdk" > local.properties
./gradlew assembleRelease
# -> app/build/outputs/apk/release/app-release.apk
```

To update the app, edit `app/src/main/assets/index.html` and rebuild.
