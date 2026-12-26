"""Fake Stratum mining pool (lab only). Menerima login/submit/keepalived,
mengirim job baru tiap 20 detik. Tidak terhubung ke jaringan Monero."""
import asyncio
import json
import os
import random

PORTS = [int(p) for p in os.environ.get("POOL_PORTS", "3333,443,8080,9100").split(",")]


def job():
    return {"blob": os.urandom(38).hex(), "job_id": f"{random.getrandbits(32):08x}",
            "target": "b88d0600", "algo": "rx/0", "height": 3200000,
            "seed_hash": os.urandom(32).hex()}


async def handle(reader, writer):
    async def pusher():
        while True:
            await asyncio.sleep(20)
            writer.write((json.dumps({"jsonrpc": "2.0", "method": "job", "params": job()}) + "\n").encode())
            await writer.drain()
    task = asyncio.create_task(pusher())
    try:
        while line := await reader.readline():
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            m, mid = msg.get("method"), msg.get("id")
            if m == "login":
                res = {"id": "lab-worker", "job": job(), "status": "OK"}
            else:
                res = {"status": "OK"}
            writer.write((json.dumps({"id": mid, "jsonrpc": "2.0", "error": None, "result": res}) + "\n").encode())
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        task.cancel()
        writer.close()


async def main():
    servers = [await asyncio.start_server(handle, "0.0.0.0", p) for p in PORTS]
    print("fakepool listening on", PORTS, flush=True)
    await asyncio.gather(*(s.serve_forever() for s in servers))


asyncio.run(main())
