plugins { id("com.android.application"); kotlin("android") }
android { namespace = "com.example.fieldnotes"; compileSdk = 35 }
dependencies {
  implementation("androidx.room:room-runtime:2.7.0")
  implementation("androidx.work:work-runtime-ktx:2.10.0")
  implementation("androidx.compose.ui:ui:1.8.0")
}
