plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "dev.orbit.app"
    compileSdk = 35
    defaultConfig {
        applicationId = "dev.orbit.app"
        minSdk = 30
        targetSdk = 35
        // each build newer than the last (minutes since 2026), so the installer takes it as an update
        versionCode = ((System.currentTimeMillis() / 60_000L) - 29_455_200L).toInt()
        versionName = "0.2.0"
        // arm64: a Galaxy Tab, any phone of these years, the Mac's emulator (WebRTC's other ABIs are 40 MB). A 32-bit
        // device (an Echo Show 5): ./gradlew assembleDebug -Pabi=armeabi-v7a
        ndk { abiFilters += (findProperty("abi") as String? ?: "arm64-v8a").split(",") }
    }
    buildTypes {
        // The debug build is the one installed (signed with this Mac's debug key, ~/.android/debug.keystore: the same
        // key every build, so a new one installs over the old, its pairing kept). No expiry, unlike the iPhone's.
        debug { isMinifyEnabled = false }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("io.github.webrtc-sdk:android:150.7871.09")              // the call's media (org.webrtc)
    implementation("androidx.webkit:webkit:1.12.1")                         // document-start script: the page's bridge
    implementation("androidx.core:core:1.13.1")                             // FileProvider: an update handed to the system installer
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0")  // pairing: the Tablet… QR code
}
