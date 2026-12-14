import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Version kommt aus app/main.py (VERSION = "x.y.z"), damit App und Server immer gleich nummeriert sind.
val dcVersion: String = Regex("""^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"""", RegexOption.MULTILINE)
    .find(rootDir.resolve("../app/main.py").readText())?.groupValues?.get(1)
    ?: error("VERSION in app/main.py nicht gefunden")
val dcVersionCode: Int = dcVersion.split(".").map { it.toInt() }.let { (a, b, c) -> a * 10000 + b * 100 + c }

// Signierung nur, wenn die Umgebungsvariablen gesetzt sind (GitHub Action mit Secrets). Sonst unsigniertes Release-APK.
val ksFile: String? = System.getenv("ANDROID_KEYSTORE_FILE")?.takeIf { it.isNotBlank() }

android {
    namespace = "io.github.badfrog18.datacollector"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.badfrog18.datacollector"
        minSdk = 26
        targetSdk = 35
        versionCode = dcVersionCode
        versionName = dcVersion
    }

    signingConfigs {
        if (ksFile != null) {
            create("release") {
                storeFile = file(ksFile)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            if (ksFile != null) signingConfig = signingConfigs.getByName("release")
        }
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        buildConfig = true
    }

    lint {
        abortOnError = true
        checkReleaseBuilds = true
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.activity:activity-ktx:1.10.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.work:work-runtime-ktx:2.10.1")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")   // echtes org.json für Unit-Tests (android.jar enthält nur Stubs)
}
