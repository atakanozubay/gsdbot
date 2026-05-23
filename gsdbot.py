import discord
from discord.ext import commands
import yt_dlp
import asyncio
import os

# ─── Config ───────────────────────────────────────────────────────────────────
TOKEN = os.getenv("DISCORD_TOKEN")  # Set your token as an env variable

# ─── Bot Setup ────────────────────────────────────────────────────────────────
intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ─── yt-dlp Options ───────────────────────────────────────────────────────────
YDL_OPTIONS = {
    "format": "bestaudio/best",
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "noplaylist": True,
    "extract_flat": False,
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}

# ─── Queue ────────────────────────────────────────────────────────────────────
queues: dict[int, list] = {}  # guild_id -> list of (title, url)


def get_queue(guild_id: int) -> list:
    if guild_id not in queues:
        queues[guild_id] = []
    return queues[guild_id]


# ─── Helpers ──────────────────────────────────────────────────────────────────
def search_youtube(query: str) -> dict | None:
    """Return info dict for the first YouTube result."""
    with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
        info = ydl.extract_info(f"ytsearch:{query}", download=False)
        if info and "entries" in info and info["entries"]:
            return info["entries"][0]
    return None


def play_next(guild_id: int, voice_client: discord.VoiceClient, ctx):
    """Play the next song in queue, if any."""
    queue = get_queue(guild_id)
    if queue:
        title, url = queue.pop(0)
        source = discord.FFmpegPCMAudio(url, **FFMPEG_OPTIONS)
        voice_client.play(
            source,
            after=lambda e: asyncio.run_coroutine_threadsafe(
                send_now_playing(ctx, title, queue, voice_client),
                bot.loop,
            ).result() if not e else print(f"[GSD] Playback error: {e}"),
        )


async def send_now_playing(ctx, title, queue, voice_client):
    await ctx.send(f"🎵 **Şimdi çalıyor:** {title}")
    # Schedule next song after a tiny delay to let FFmpeg settle
    await asyncio.sleep(0.5)
    if not voice_client.is_playing() and queue:
        play_next(ctx.guild.id, voice_client, ctx)


# ─── Commands ─────────────────────────────────────────────────────────────────
@bot.command(name="gsd")
async def gsd(ctx: commands.Context, *, query: str):
    """Search YouTube and play (or queue) a song."""

    # Must be in a voice channel
    if not ctx.author.voice or not ctx.author.voice.channel:
        await ctx.send("❌ Önce bir ses kanalına gir, lan!")
        return

    channel = ctx.author.voice.channel

    # Join / move to voice channel
    if ctx.voice_client is None:
        voice_client = await channel.connect()
    else:
        voice_client = ctx.voice_client
        if voice_client.channel != channel:
            await voice_client.move_to(channel)

    await ctx.send(f"🔍 **YouTube'da aranıyor:** {query}")

    # Search in a thread so we don't block the event loop
    loop = asyncio.get_event_loop()
    info = await loop.run_in_executor(None, search_youtube, query)

    if not info:
        await ctx.send("❌ Şarkı bulunamadı. Farklı bir şey dene.")
        return

    title = info.get("title", "Bilinmeyen Şarkı")
    url   = info.get("url") or info.get("webpage_url")

    queue = get_queue(ctx.guild.id)

    if voice_client.is_playing() or voice_client.is_paused():
        queue.append((title, url))
        await ctx.send(f"📋 **Kuyruğa eklendi ({len(queue)}):** {title}")
    else:
        queue.insert(0, (title, url))
        play_next(ctx.guild.id, voice_client, ctx)
        await ctx.send(f"🎵 **Şimdi çalıyor:** {title}")


@bot.command(name="dur")
async def dur(ctx: commands.Context):
    """Pause playback."""
    if ctx.voice_client and ctx.voice_client.is_playing():
        ctx.voice_client.pause()
        await ctx.send("⏸️ Duraklatıldı.")
    else:
        await ctx.send("❌ Şu an çalan bir şey yok.")


@bot.command(name="devam")
async def devam(ctx: commands.Context):
    """Resume playback."""
    if ctx.voice_client and ctx.voice_client.is_paused():
        ctx.voice_client.resume()
        await ctx.send("▶️ Devam ediyor.")
    else:
        await ctx.send("❌ Duraklatılmış bir şey yok.")


@bot.command(name="atla")
async def atla(ctx: commands.Context):
    """Skip the current song."""
    if ctx.voice_client and ctx.voice_client.is_playing():
        ctx.voice_client.stop()
        await ctx.send("⏭️ Atlandı.")
    else:
        await ctx.send("❌ Atlanacak bir şey yok.")


@bot.command(name="kuyruk")
async def kuyruk(ctx: commands.Context):
    """Show the current queue."""
    queue = get_queue(ctx.guild.id)
    if not queue:
        await ctx.send("📋 Kuyruk boş.")
        return
    lines = [f"{i+1}. {title}" for i, (title, _) in enumerate(queue)]
    await ctx.send("📋 **Kuyruk:**\n" + "\n".join(lines))


@bot.command(name="dur_git")
async def dur_git(ctx: commands.Context):
    """Stop playback, clear queue, and disconnect."""
    guild_id = ctx.guild.id
    if guild_id in queues:
        queues[guild_id].clear()
    if ctx.voice_client:
        ctx.voice_client.stop()
        await ctx.voice_client.disconnect()
    await ctx.send("👋 Görüşürüz!")


# ─── Events ───────────────────────────────────────────────────────────────────
@bot.event
async def on_ready():
    print(f"[GSD] {bot.user} olarak giriş yapıldı. Hazır!")


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingRequiredArgument):
        await ctx.send("❌ Kullanım: `!gsd <şarkı adı>` — örnek: `!gsd dua lipa new rules`")
    else:
        print(f"[GSD] Hata: {error}")


# ─── Run ──────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN ortam değişkeni ayarlanmamış!")
    bot.run(TOKEN)
