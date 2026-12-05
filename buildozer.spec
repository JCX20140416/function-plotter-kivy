[app]
title = 函数图像生成器
package.name = functionplotter
package.domain = org.workbuddy
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json,txt,ttf,otf
version = 1.0
requirements = python3,kivy
; 关键修复：p4a 默认 master 分支在 pip 26.3 下报 capture_logging 导入错误，
; 官方已修复在 develop 分支（python-for-android issue #3411）
p4a.branch = develop
orientation = all
icon.filename = icon.png
android.permissions =
; develop 分支验证通过的组合（issue #3411）
android.api = 36
android.ndk = 29
android.minapi = 21
; 只编译 arm64-v8a：覆盖绝大多数近 8 年的手机，内存/磁盘/时间直接减半
android.archs = arm64-v8a
android.accept_sdk_license = True
fullscreen = 0

[buildozer]
log_level = 2
warn_on_root = 0
