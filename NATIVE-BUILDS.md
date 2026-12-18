# Native builds ready

All three native jobs passed backend tests, frozen dependency checks, and a native UI check that opened the focus view and rendered all 14 daily sections.

Verified build: https://github.com/ahmoodio/khutwa-desktop/actions/runs/50142208785
Source commit: f8a096531798fc081bb796c27be5453feb9efedb

- Windows x64: https://github.com/ahmoodio/khutwa-desktop/actions/runs/50142208785/artifacts/17158670292
- macOS Apple Silicon: https://github.com/ahmoodio/khutwa-desktop/actions/runs/50142208785/artifacts/17157917962
- macOS Intel: https://github.com/ahmoodio/khutwa-desktop/actions/runs/50142208785/artifacts/17158796720

Download the artifact ZIP and extract it. Windows contains an inner portable ZIP; extract that whole folder before running Khutwa.exe. Mac downloads contain Khutwa.app in a ZIP plus a DMG. Copy the whole Khutwa folder out of the disk image into a writable folder such as Documents. Keep app and data together. Python and Qt are included. Developer ID signing/notarization is not configured.

GitHub artifact downloads require your repository access and expire on 2027-03-17; keep a local copy to share the ZIP with your friend.
