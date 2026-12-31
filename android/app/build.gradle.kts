import java.net.URI

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// CI passes the tag's version (android-v0.2.1 -> 0.2.1); versionCode is
// derived so a newer tag always installs over an older one.
val appVersion = System.getenv("GYMCOACH_VERSION")?.takeIf { it.isNotBlank() } ?: "0.1.0"
val appVersionCode = appVersion.split(".").map { it.toInt() }
    .let { (major, minor, patch) -> major * 10000 + minor * 100 + patch }

// Android only updates an installed app when the signature matches. Without
// this keystore every CI runner signs with its own throwaway debug key
// (scripts/android-signing-setup.sh creates the key and the CI secrets).
val stableKeystore = System.getenv("GYMCOACH_KEYSTORE")
    ?.takeIf { it.isNotBlank() && file(it).exists() }

android {
    namespace = "com.fekitech.gymcoach"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.fekitech.gymcoach"
        minSdk = 26 // XML-only adaptive icon; MediaPipe Tasks needs 24+
        targetSdk = 35
        versionCode = appVersionCode
        versionName = appVersion
    }

    if (stableKeystore != null) {
        signingConfigs.getByName("debug") {
            storeFile = file(stableKeystore)
            storeType = "pkcs12"
            storePassword = System.getenv("GYMCOACH_KEYSTORE_PASSWORD")
            keyAlias = "gymcoach"
            keyPassword = System.getenv("GYMCOACH_KEYSTORE_PASSWORD")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false // demo distribution is the debug APK
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    val camerax = "1.3.4"
    implementation("androidx.camera:camera-core:$camerax")
    implementation("androidx.camera:camera-camera2:$camerax")
    implementation("androidx.camera:camera-lifecycle:$camerax")
    implementation("androidx.camera:camera-view:$camerax")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.core:core-ktx:1.13.1")
    // Pose landmarks — MediaPipe Tasks Vision (roadmap: "MediaPipe Tasks, Kotlin")
    implementation("com.google.mediapipe:tasks-vision:0.10.14")

    testImplementation("junit:junit:4.13.2")
    // parity replay reads data/parity_fixtures.json (org.json is part of
    // Android at runtime but absent from local JVM unit tests)
    testImplementation("org.json:json:20240303")
}

// The pose model is fetched at build time (like the desktop's ensure_model),
// never committed: ~5 MB binary, and *.task is gitignored repo-wide.
val poseModelFile = layout.projectDirectory
    .file("src/main/assets/pose_landmarker_lite.task").asFile
val poseModelUrl = "https://storage.googleapis.com/mediapipe-models/" +
    "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"

val downloadPoseModel = tasks.register("downloadPoseModel") {
    outputs.file(poseModelFile)
    doLast {
        if (!poseModelFile.exists()) {
            poseModelFile.parentFile.mkdirs()
            logger.lifecycle("Downloading pose model -> $poseModelFile")
            URI(poseModelUrl).toURL().openStream().use { input ->
                poseModelFile.outputStream().use { input.copyTo(it) }
            }
        }
    }
}
tasks.named("preBuild") { dependsOn(downloadPoseModel) }
