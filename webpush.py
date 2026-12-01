# -*- coding: utf-8 -*-
"""웹 푸시 보내기 (RFC 8291 aes128gcm 암호화 + RFC 8292 VAPID) · cryptography 하나만 사용"""
import base64, hashlib, hmac, json, os, time, struct, urllib.request, urllib.parse
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

SUB = 'https://hong-seok-young.github.io/sapporo-trip/'


def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip('=')


def ub64(s):
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def hkdf_extract(salt, ikm):
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def hkdf_expand(prk, info, n):
    return hmac.new(prk, info + b'\x01', hashlib.sha256).digest()[:n]


def encrypt(p256dh, auth, plaintext, salt=None, as_key=None):
    """구독자 공개키(p256dh) · auth 비밀로 aes128gcm 본문 만들기"""
    ua_pub = ub64(p256dh) if isinstance(p256dh, str) else p256dh
    auth_s = ub64(auth) if isinstance(auth, str) else auth
    as_key = as_key or ec.generate_private_key(ec.SECP256R1())
    as_pub = as_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub)
    secret = as_key.exchange(ec.ECDH(), ua_key)
    ikm = hkdf_expand(hkdf_extract(auth_s, secret), b'WebPush: info\x00' + ua_pub + as_pub, 32)
    salt = salt or os.urandom(16)
    prk = hkdf_extract(salt, ikm)
    cek = hkdf_expand(prk, b'Content-Encoding: aes128gcm\x00', 16)
    nonce = hkdf_expand(prk, b'Content-Encoding: nonce\x00', 12)
    ct = AESGCM(cek).encrypt(nonce, plaintext + b'\x02', None)
    return salt + struct.pack('!I', 4096) + bytes([len(as_pub)]) + as_pub + ct


def vapid_headers(endpoint, priv_pem):
    key = serialization.load_pem_private_key(priv_pem.encode() if isinstance(priv_pem, str) else priv_pem, None)
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    u = urllib.parse.urlsplit(endpoint)
    head = b64u(json.dumps({'typ': 'JWT', 'alg': 'ES256'}, separators=(',', ':')).encode())
    body = b64u(json.dumps({'aud': '%s://%s' % (u.scheme, u.netloc), 'exp': int(time.time()) + 12 * 3600, 'sub': SUB}, separators=(',', ':')).encode())
    r, s = decode_dss_signature(key.sign((head + '.' + body).encode(), ec.ECDSA(hashes.SHA256())))
    jwt = head + '.' + body + '.' + b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))
    return {'Authorization': 'vapid t=%s, k=%s' % (jwt, b64u(pub))}


def send(sub, payload, priv_pem, ttl=6 * 3600):
    """sub = 브라우저 PushSubscription.toJSON() · 성공이면 201 등 2xx, 만료면 404/410"""
    data = encrypt(sub['keys']['p256dh'], sub['keys']['auth'], json.dumps(payload, ensure_ascii=False).encode('utf-8'))
    h = {'Content-Encoding': 'aes128gcm', 'Content-Type': 'application/octet-stream', 'TTL': str(ttl), 'Urgency': 'high'}
    h.update(vapid_headers(sub['endpoint'], priv_pem))
    req = urllib.request.Request(sub['endpoint'], data=data, headers=h, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
