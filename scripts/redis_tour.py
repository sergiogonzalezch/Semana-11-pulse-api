"""Los cinco tipos de dato de Redis, desde Python, con datos de Pulse. Borra lo que crea.

Uso, desde pulse-api/ y con Redis corriendo:   uv run python -m scripts.redis_tour
"""

# asyncio corre la función async; Redis es el cliente async de redis-py
import asyncio

from redis.asyncio import Redis

# La URL de Redis sale de Settings, como todo lo demás
from app.config import settings

# Todas las keys del tour empiezan igual: así se encuentran y se borran juntas
PREFIX = "tour:"


async def main() -> None:
    # decode_responses=True: Redis devuelve str en vez de bytes (b"ben_carter")
    client = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        # PING: la prueba más barata de que hay alguien del otro lado
        print("PING ->", await client.ping())

        # String: un contador atómico. INCR crea la key en 0 si no existe
        views = f"{PREFIX}views:post:1"
        for _ in range(3):
            await client.incr(views)
        print("string  views:post:1 ->", await client.get(views))

        # Hash: un mini documento; HINCRBY cambia un campo sin tocar los demás
        user = f"{PREFIX}user:2"
        await client.hset(user, mapping={"username": "ben_carter", "role": "editor", "posts": 7})
        await client.hincrby(user, "posts", 1)
        print("hash    user:2 ->", await client.hgetall(user))

        # List: lo más nuevo adelante (LPUSH) y solo los dos últimos (LTRIM)
        feed = f"{PREFIX}feed:ben"
        for actor in ("kai_tanaka", "chloe_kim", "ana_garcia"):
            await client.lpush(feed, f"{actor} commented on post 1")
        await client.ltrim(feed, 0, 1)
        print("list    feed:ben ->", await client.lrange(feed, 0, -1))

        # Set: sin repetidos; SINTER da lo que dos posts tienen en común
        await client.sadd(f"{PREFIX}post:1:tags", "python", "fastapi", "testing")
        await client.sadd(f"{PREFIX}post:2:tags", "python", "redis")
        common = await client.sinter(f"{PREFIX}post:1:tags", f"{PREFIX}post:2:tags")
        print("set     tags en común ->", common)

        # Sorted set: un ranking que se ordena solo por su score
        trending = f"{PREFIX}trending"
        for post, points in (("post:1", 1), ("post:3", 1), ("post:1", 5), ("post:7", 2)):
            await client.zincrby(trending, points, post)
        # Los tres primeros, del score más alto al más bajo, con su score
        print("zset    trending ->", await client.zrevrange(trending, 0, 2, withscores=True))

        # Limpieza: SCAN recorre las keys de a poco (KEYS bloquearía a Redis con millones)
        keys = [key async for key in client.scan_iter(match=f"{PREFIX}*")]
        print("borradas:", await client.delete(*keys))
    # Pase lo que pase, se cierran las conexiones del pool
    finally:
        await client.aclose()


# asyncio.run arranca el event loop y corre main() hasta que termine
if __name__ == "__main__":
    asyncio.run(main())
