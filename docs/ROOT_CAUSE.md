# Root Cause — Audio Reception Failure

## Diagnostic (2026-05-23)

### Symptôme
`add_socket_listener` callback registered, `[MIC] active` logged, but `_on_packet` never processes valid audio.

### Root Cause
**NaCl decryption mode mismatch.** Discord uses `aead_xchacha20_poly1305_rtpsize` which requires:
- `nacl.secret.Aead` (Authenticated Encryption with Associated Data)
- RTP header as AAD (additional authenticated data)
- Nonce construction: 24-byte buffer, last 4 bytes from packet

Our code used `nacl.secret.SecretBox` (XSalsa20-Poly1305 without AEAD) which fails to decrypt Discord's AEAD-encrypted packets.

### Secondary Issues
| Bug | Impact |
|---|---|
| SSRC at `header[3]` instead of `header[4]` | SSRC = timestamp, unstable SSRCs |
| Missing speaking hook | No SSRC→user_id mapping |
| Missing RTP extension/padding stripping | Corrupt payload decoding |
| `stop()` uses `conn.listener.remove_packet_listener` | Method not found |
| No UDP keepalive | Discord drops session after 60s |

### Fix Reference
The Hermes Gateway code at `gateway/platforms/discord.py` (lines 153-500) contains the correct implementation.

### Fix Plan
1. Replace `SecretBox` with `Aead` decryption
2. Fix SSRC extraction: `header[4]`
3. Add speaking hook (from Gateway code)
4. Add RTP extension/padding handling
5. Fix `stop()` to use `remove_socket_listener`
6. Add UDP keepalive every 15s
