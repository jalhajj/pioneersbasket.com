#!/usr/bin/env python3
"""Encrypt the Agent Hub data files on the website, so they are useless without an approved login.

Each JSON file becomes {"enc": 1, "k": ..., "iv": ..., "d": ...}:
  d  = AES-256-GCM(gzip(original JSON)) with a fresh random key per file
  k  = that AES key wrapped with RSA-OAEP-SHA256 using tools/hub_public_key.pem (public, safe in the repo)
The matching private key is only in Supabase (private.pb_hub_secret), handed by public.pb_hub_key() to approved agents.
Files that are already encrypted are left as they are.

python encrypt_hub.py PUBLIC_KEY.pem FILE_OR_DIR [...]
"""
import base64, gzip, json, os, sys
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

def load_key(pem_path):
    return serialization.load_pem_public_key(open(pem_path, "rb").read())

def is_encrypted(path):
    with open(path, "rb") as f:
        head = f.read(16)
    return head.startswith(b'{"enc":1')

def encrypt_file(pub, path):
    if is_encrypted(path):
        return False
    raw = open(path, "rb").read()
    json.loads(raw)  # only valid JSON gets encrypted
    key, iv = AESGCM.generate_key(bit_length=256), os.urandom(12)
    d = AESGCM(key).encrypt(iv, gzip.compress(raw, 9, mtime=0), None)
    k = pub.encrypt(key, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    b = lambda x: base64.b64encode(x).decode()
    with open(path, "w") as f:
        f.write('{"enc":1,"k":"%s","iv":"%s","d":"%s"}' % (b(k), b(iv), b(d)))
    return True

def encrypt_paths(pem_path, paths):
    pub, n = load_key(pem_path), 0
    for p in paths:
        files = [os.path.join(r, f) for r, _, fs in os.walk(p) for f in fs] if os.path.isdir(p) else [p]
        for f in files:
            if f.endswith(".json") and os.path.exists(f):
                n += encrypt_file(pub, f)
    return n

if __name__ == "__main__":
    print("encrypted", encrypt_paths(sys.argv[1], sys.argv[2:]), "files")
