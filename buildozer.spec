[app]
title = Grinding Polishing Control
package.name = grindingpolishingcontrol
package.domain = org.yourlab

source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 1.0

requirements = python3,kivy,pyjnius,android

orientation = portrait
fullscreen = 0

# Bluetooth Classic (SPP) + the runtime permissions needed on Android 12+
android.permissions = BLUETOOTH,BLUETOOTH_ADMIN,BLUETOOTH_CONNECT,BLUETOOTH_SCAN,ACCESS_FINE_LOCATION

android.api = 33
android.minapi = 23
android.ndk = 25b
android.archs = arm64-v8a,armeabi-v7a
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1
