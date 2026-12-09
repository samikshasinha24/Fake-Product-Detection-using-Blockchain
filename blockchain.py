"""Simple SHA-256 blockchain with proof-of-work, saved to data/chain.json."""
import hashlib
import json
import os
import threading
import time

CHAIN_FILE = os.path.join(os.path.dirname(__file__), "data", "chain.json")
DIFFICULTY = 3  # hash must start with "000"


class Block:
    def __init__(self, index, timestamp, data, previous_hash, nonce=0, hash_=None):
        self.index = index
        self.timestamp = timestamp
        self.data = data
        self.previous_hash = previous_hash
        self.nonce = nonce
        self.hash = hash_ or self.compute_hash()

    def compute_hash(self):
        payload = json.dumps(
            {
                "index": self.index,
                "timestamp": self.timestamp,
                "data": self.data,
                "previous_hash": self.previous_hash,
                "nonce": self.nonce,
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode()).hexdigest()

    def mine(self):
        while True:
            h = self.compute_hash()
            if h.startswith("0" * DIFFICULTY):
                self.hash = h
                return
            self.nonce += 1

    def to_dict(self):
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "data": self.data,
            "previous_hash": self.previous_hash,
            "nonce": self.nonce,
            "hash": self.hash,
        }


class Blockchain:
    def __init__(self, path=CHAIN_FILE):
        self.path = path
        self.lock = threading.Lock()
        self.chain = []
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        if os.path.exists(self.path):
            self._load()
        else:
            self._create_genesis()

    def _create_genesis(self):
        genesis = Block(0, time.time(), {"info": "Genesis Block"}, "0")
        genesis.mine()
        self.chain = [genesis]
        self._save()

    def _load(self):
        with open(self.path, "r") as f:
            raw = json.load(f)
        self.chain = [
            Block(b["index"], b["timestamp"], b["data"], b["previous_hash"], b["nonce"], b["hash"])
            for b in raw
        ]

    def _save(self):
        with open(self.path, "w") as f:
            json.dump([b.to_dict() for b in self.chain], f, indent=2)

    def add_product(self, data):
        """Mine a new block holding product data and append it."""
        with self.lock:
            block = Block(len(self.chain), time.time(), data, self.chain[-1].hash)
            block.mine()
            self.chain.append(block)
            self._save()
            return block

    def find_product(self, product_id):
        for block in self.chain[1:]:
            if block.data.get("product_id") == product_id:
                return block
        return None

    def is_valid(self):
        """Re-check every hash and every link. Returns (ok, message)."""
        for i, block in enumerate(self.chain):
            if block.hash != block.compute_hash():
                return False, f"Block {i} data was modified (hash mismatch)."
            if not block.hash.startswith("0" * DIFFICULTY):
                return False, f"Block {i} has invalid proof-of-work."
            if i > 0 and block.previous_hash != self.chain[i - 1].hash:
                return False, f"Block {i} is not linked to block {i - 1}."
        return True, "Blockchain is valid."
