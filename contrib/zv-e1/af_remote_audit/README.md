# ZV-E1 `2.02` `cpActAfWindowRemoteSend` Audit (`N/A` / Absent in `cpapp-b.bin`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware** (negative binary audit + ARM32 Thumb-2 Unicorn execution on unpacked ZV-E1 `2.02` `cpapp-b.bin`).

## Conclusion

**Do NOT build a `cpActAfWindowRemoteSend` patch step for ZV-E1 `2.02`.**

Unlike `fx30` (`fx30#38`) and `a7c2`, where dedicated `cpActAfWindowRemoteSend` and `cpActTrackingFrameRemoteSend` classes contain `+/-5px` `4:3` guard checks against `vmov.f64 d*, #5.0`, ZV-E1 `2.02` `cpapp-b.bin` does **not** have `cpActAfWindowRemoteSend` or `cpActTrackingFrameRemoteSend`.

Its single `15cpActRemoteSend` coordinate converter (`VA 0x0129288..0x0129458`) linearly rescales coordinates using the `(out_W, out_H)` tables at `0x0cac010` / `0x0cabfd0` with no `+/-5px` drop guard. The only `4:3 LCD +/-5px` AF rect guards in ZV-E1 `cpapp-b.bin` are `0x0128664` (`cpActAfWindow`) and `0x01295ea` (`cpActTrackingFrame`), which belong to `desqueeze_af` (`#54`) and are untouched here.

## Verified ZV-E1 `2.02` Binary Proof

Target image:
- `cpapp-b.bin` SHA-256: `8e1ee4c48ee1c94c9edd6fe71f6633b7ba689d71ca4998feb1a421bf7b49de2a` (`17,851,808` bytes, base `VA = 0x00108000`)

Verified observations:
1. **Absent RTTI / symbols:** `b"cpActAfWindowRemoteSend"` and `b"cpActTrackingFrameRemoteSend"` both have `0` hits in `cpapp-b.bin`.
2. **Present RTTI:**
   - `13cpActAfWindow` at file `0xe044d3` (`VA 0x0f0c4d3`)
   - `15cpActRemoteSend` at file `0xba3f90` (`VA 0x0cabf90`)
   - `18cpActTrackingFrame` at file `0xba4270` (`VA 0x0cac270`)
3. **Full binary `vmov.f64 d*, #5.0` scan (`hw1 == 0xeeb1`, `(hw2 & 0x0fff) == 0x0b04`):**
   - Only 3 hits in all `17.85 MB`:
     - `VA 0x0128664` (file `0x020664`, `d4`) — `cpActAfWindow`
     - `VA 0x01295ea` (file `0x0215ea`, `d0`) — `cpActTrackingFrame`
     - `VA 0x0132644` (file `0x02a644`, `d10`) — non-RemoteSend guard
   - `0` hits inside `0x0129288..0x0129458` (`cpActRemoteSend`).
4. **`cpActRemoteSend` mapper (`VA 0x0129288..0x0129458`) & ARM32 Thumb-2 Unicorn execution:**
   - Calls `0x063b624` / `0x063b664`, reading `out_W` (`0x0cac010`) and `out_H` (`0x0cabfd0`):
     `idx 0..5 -> (640x480, 640x427, 640x360, 480x480, 640x480, 640x338)`.
   - ARM32 Thumb-2 Unicorn results on `0x0129288` with `(100,100,200,200)` and `2x2` `(10,10,12,12)`:
     - `idx=0 (640x480)` -> `(100, 100, 200, 200)` and `(10, 10, 12, 12)`
     - `idx=1 (640x427, 3:2)` -> `(100, 112, 200, 225)` and `(10, 11, 12, 13)`
     - `idx=3 (480x480, 1:1)` -> `(133, 100, 267, 200)` and `(13, 10, 16, 12)`
     - `idx=5 (640x338)` -> `(100, 142, 200, 284)` and `(10, 14, 12, 17)`
   - Small `2x2` rectangles are scaled accurately without any `+/-5px` drop.
