import json
import os
import random
import time
import asyncio
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv
import yt_dlp

load_dotenv()
TOKEN = os.getenv("MTU3NTgyNTEwODY3MTY2NDMzMA.Go_Nn_.QHkNbXoB7Ymz2n5Rn-tGfaeocEn7JU2rAZWR_U")

PLAYLIST_PATH = "data/playlist.json"
USERS_PATH = "data/users.json"

YTDL_OPTS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "default_search": "ytsearch",
}

FFMPEG_OPTS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True

bot = commands.Bot(command_prefix=commands.when_mentioned_or("K", "k"), intents=intents, help_command=None)

# Trạng thái phát nhạc theo từng server (guild_id)
guild_states = {}


def get_state(guild_id: int):
    if guild_id not in guild_states:
        guild_states[guild_id] = {
            "queue": [],          # list of dict: {title, url, requester}
            "current": None,        # dict đang phát
            "auto_random": False,
            "recent_ids": [],     # tránh lặp lại liên tiếp
            "text_channel": None,
        }
    return guild_states[guild_id]


def load_playlist():
    if not os.path.exists(PLAYLIST_PATH):
        return []
    with open(PLAYLIST_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_users():
    os.makedirs(os.path.dirname(USERS_PATH), exist_ok=True)
    if not os.path.exists(USERS_PATH):
        with open(USERS_PATH, "w", encoding="utf-8") as f:
            json.dump({}, f)
    with open(USERS_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_users(data):
    os.makedirs(os.path.dirname(USERS_PATH), exist_ok=True)
    with open(USERS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_level_title(candy: int) -> str:
    if candy >= 400:
        return "Trùm Kẹo Con 👑"
    if candy >= 150:
        return "Kẹo Dẻo Ngọt Ngào 🍬"
    if candy >= 50:
        return "Kẹo Bông Gòn ☁️"
    return "Kẹo Mút Mới Nhú 🍭"


def reward_user(user_id: int, points: int, is_play: bool = False, cooldown_sec: int = 3):
    users = load_users()
    uid = str(user_id)
    now = time.time()

    if uid not in users:
        users[uid] = {
            "candy": 0,
            "plays": 0,
            "commands": 0,
            "last_reward": 0.0,
        }

    u = users[uid]
    u["commands"] += 1
    if is_play:
        u["plays"] += 1

    earned = 0
    if now - u.get("last_reward", 0.0) >= cooldown_sec:
        u["candy"] += points
        u["last_reward"] = now
        earned = points

    save_users(users)
    return u, earned


def make_embed(title: str, description: str = "", color: int = 0xFF85B3):
    emb = discord.Embed(title=title, description=description, color=color)
    emb.set_footer(text="Kẹo Con Playlist 🍬 • Prefix: K / k hoặc Slash /")
    return emb


def resolve_song(query: str):
    playlist = load_playlist()
    q = query.strip()

    # 1. Tìm theo ID số
    if q.isdigit():
        song_id = int(q)
        for item in playlist:
            if item.get("id") == song_id:
                return {"id": item["id"], "title": item["title"], "url": item["url"]}

    # 2. Tìm theo URL khớp trong playlist
    for item in playlist:
        if item.get("url", "").strip() == q:
            return {"id": item["id"], "title": item["title"], "url": item["url"]}

    # 3. Tìm theo tên bài hát (không phân biệt hoa thường)
    q_lower = q.lower()
    for item in playlist:
        if q_lower == item.get("title", "").lower():
            return {"id": item["id"], "title": item["title"], "url": item["url"]}
    for item in playlist:
        if q_lower in item.get("title", "").lower():
            return {"id": item["id"], "title": item["title"], "url": item["url"]}

    # 4. Nếu là URL ngoài hoặc tên lạ -> trả về trực tiếp để yt-dlp xử lý
    if q.startswith("http://") or q.startswith("https://"):
        return {"id": None, "title": q, "url": q}

    return {"id": None, "title": q, "url": f"ytsearch1:{q}"}


async def extract_audio_url(url: str):
    loop = asyncio.get_running_loop()

    def _run():
        with yt_dlp.YoutubeDL(YTDL_OPTS) as ydl:
            info = ydl.extract_info(url, download=False)
            if "entries" in info and info["entries"]:
                info = info["entries"][0]
            return info.get("url"), info.get("title")

    return await loop.run_in_executor(None, _run)


async def play_next(guild: discord.Guild):
    state = get_state(guild.id)
    vc = guild.voice_client
    if not vc or not vc.is_connected():
        state["current"] = None
        return

    # Nếu còn nhạc trong queue thì phát tiếp
    if state["queue"]:
        next_song = state["queue"].pop(0)
    elif state["auto_random"]:
        playlist = load_playlist()
        if not playlist:
            state["current"] = None
            return
        candidates = [s for s in playlist if s.get("id") not in state["recent_ids"]] or playlist
        chosen = random.choice(candidates)
        next_song = {
            "id": chosen.get("id"),
            "title": chosen["title"],
            "url": chosen["url"],
            "requester": "AutoRandom 🎲",
        }
    else:
        state["current"] = None
        return

    if next_song.get("id") is not None:
        state["recent_ids"].append(next_song["id"])
        state["recent_ids"] = state["recent_ids"][-5:]

    try:
        stream_url, yt_title = await extract_audio_url(next_song["url"])
        if not stream_url:
            raise RuntimeError("Không lấy được luồng âm thanh.")
        if yt_title and (next_song["url"].startswith("ytsearch:") or next_song["title"] == next_song["url"]):
            next_song["title"] = yt_title

        state["current"] = next_song

        def _after(error):
            if error:
                print(f"[Audio Error] {error}")
            fut = asyncio.run_coroutine_threadsafe(play_next(guild), bot.loop)
            try:
                fut.result()
            except Exception as e:
                print(f"[After Play Error] {e}")

        source = discord.FFmpegPCMAudio(stream_url, **FFMPEG_OPTS)
        vc.play(source, after=_after)

        if state["text_channel"]:
            emb = make_embed(
                "🎶 Đang phát nhạc ngọt",
                f"**{next_song['title']}**\nNgười mở: {next_song.get('requester', 'Bot')}",
            )
            await state["text_channel"].send(embed=emb)

    except Exception as e:
        if state["text_channel"]:
            await state["text_channel"].send(
                embed=make_embed("⚠️ Lỗi phát bài", f"Bỏ qua **{next_song['title']}** do lỗi: `{e}`", 0xFF5555)
            )
        await play_next(guild)


async def ensure_voice(guild: discord.Guild, member: discord.Member, text_channel):
    state = get_state(guild.id)
    state["text_channel"] = text_channel

    if not member.voice or not member.voice.channel:
        return None, "Bạn cần vào một **kênh thoại** trước khi dùng lệnh này!"

    target_vc = member.voice.channel
    vc = guild.voice_client

    if vc and vc.is_connected():
        if vc.channel.id != target_vc.id:
            if len([m for m in vc.channel.members if not m.bot]) > 0:
                return None, f"Bot đang phát ở kênh thoại **{vc.channel.name}**!"
            await vc.move_to(target_vc)
    else:
        vc = await target_vc.connect()

    return vc, None


# --- CÁC HÀM XỬ LÝ CHUNG CHO CẢ SLASH & PREFIX ---

def build_help_embed():
    desc = (
        "**📋 HỆ THỐNG & DANH SÁCH**\n"
        "`/help` / `Khelp` — Xem toàn bộ lệnh (luôn đứng đầu)\n"
        "`/playlist` / `Kplaylist` — Xem danh sách nhạc & ID\n"
        "`/queue` / `Kqueue` — Xem hàng chờ nhạc\n"
        "`/np` / `Knp` — Xem bài đang phát\n"
        "`/mood` / `Kmood` — Gợi ý nhạc theo tâm trạng\n\n"
        "**🎧 KÊNH THOẠI & PHÁT NHẠC**\n"
        "`/play <tên/ID/link>` / `Kplay <tên/ID/link>` — Vào kênh thoại & mở nhạc\n"
        "`/random` / `Krandom` — Chọn ngẫu nhiên 1 bài & phát\n"
        "`/autorandom` / `Kautorandom` — Bật/Tắt tự động phát ngẫu nhiên\n"
        "`/skip` / `Kskip` — Bỏ qua bài hiện tại\n"
        "`/stopplay` / `Kstopplay` — Dừng hết nhạc & rời kênh thoại\n\n"
        "**🍬 KẸO CON**\n"
        "`/keoconlevel` / `Kkeoconlevel` — Kiểm tra số kẹo & cấp độ\n"
        "`/keocontop` / `Ktop` — Bảng xếp hạng Kẹo Con\n"
        "`/tangkeo @user` / `Ktangkeo @user` — Tặng kẹo cho người khác"
    )
    return make_embed("🍬 Kẹo Con Playlist — Danh Sách Lệnh", desc)


def build_playlist_embed(page: int = 1):
    playlist = load_playlist()
    if not playlist:
        return make_embed("🎵 Playlist trống", "Chưa có bài hát nào trong `data/playlist.json`.")

    per_page = 24
    total_pages = max(1, (len(playlist) + per_page - 1) // per_page)
    page = max(1, min(page, total_pages))

    start = (page - 1) * per_page
    chunk = playlist[start:start + per_page]
    lines = [f"`#{item['id']}` — **{item['title']}**" for item in chunk]
    return make_embed(
        f"🎵 Danh Sách Nhạc Ngọt (Trang {page}/{total_pages})",
        "\n".join(lines) + "\n\nDùng `/play <ID hoặc Tên>` hoặc `Kplay <ID hoặc Tên>` để mở."
    )


async def handle_play_logic(guild: discord.Guild, member: discord.Member, text_channel, query: str):
    vc, err = await ensure_voice(guild, member, text_channel)
    if err:
        reward_user(member.id, 1, is_play=False)
        return make_embed("🍬 Nhắc nhẹ", err, 0xFFB347)

    song = resolve_song(query)
    song["requester"] = member.mention
    state = get_state(guild.id)

    u, earned = reward_user(member.id, 5, is_play=True)
    bonus_text = f" (+{earned} 🍬)" if earned else ""

    if vc.is_playing() or vc.is_paused() or state["current"] is not None:
        state["queue"].append(song)
        return make_embed(
            "➕ Đã thêm vào hàng chờ",
            f"**{song['title']}** (Vị trí #{len(state['queue'])}) • {member.mention}{bonus_text}"
        )

    state["queue"].append(song)
    await play_next(guild)
    return make_embed(
        "🎧 Bắt đầu phiên nghe nhạc",
        f"Đang chuẩn bị phát **{song['title']}** tại **{vc.channel.name}**{bonus_text}"
    )


async def handle_random_logic(guild: discord.Guild, member: discord.Member, text_channel):
    playlist = load_playlist()
    if not playlist:
        reward_user(member.id, 1, is_play=False)
        return make_embed("⚠️ Trống danh sách", "Không có bài nào trong playlist.", 0xFF5555)
    chosen = random.choice(playlist)
    return await handle_play_logic(guild, member, text_channel, str(chosen["id"]))


def handle_autorandom_logic(guild: discord.Guild, member: discord.Member):
    reward_user(member.id, 1, is_play=False)
    state = get_state(guild.id)
    state["auto_random"] = not state["auto_random"]
    status = "BẬT ✅" if state["auto_random"] else "TẮT ❌"
    return make_embed("🎲 AutoRandom", f"Chế độ tự động phát ngẫu nhiên hiện đang **{status}**.")


async def handle_skip_logic(guild: discord.Guild, member: discord.Member):
    reward_user(member.id, 1, is_play=False)
    vc = guild.voice_client
    if not vc or not vc.is_connected() or not vc.is_playing():
        return make_embed("⏭️ Bỏ qua", "Hiện không có bài nào đang phát.")
    vc.stop()
    return make_embed("⏭️ Đã bỏ qua bài", f"Đã chuyển sang bài tiếp theo theo yêu cầu của {member.mention}.")


async def handle_stop_logic(guild: discord.Guild, member: discord.Member):
    reward_user(member.id, 1, is_play=False)
    state = get_state(guild.id)
    state["queue"].clear()
    state["current"] = None
    state["auto_random"] = False

    vc = guild.voice_client
    if vc and vc.is_connected():
        vc.stop()
        await vc.disconnect()

    return make_embed("🛑 Đã dừng phát nhạc", f"Bot đã dừng toàn bộ nhạc và rời kênh thoại ({member.mention}).")


def handle_queue_logic(guild: discord.Guild, member: discord.Member):
    reward_user(member.id, 1, is_play=False)
    state = get_state(guild.id)
    cur = state["current"]
    cur_line = f"**Đang phát:** {cur['title']} ({cur.get('requester', 'Bot')})" if cur else "**Đang phát:** Không có"

    if not state["queue"]:
        q_lines = "Hàng chờ đang trống."
    else:
        q_lines = "\n".join([f"`{i+1}.` **{s['title']}** — {s.get('requester', 'Bot')}" for i, s in enumerate(state["queue"][:15])])
        if len(state["queue"]) > 15:
            q_lines += f"\n...và còn {len(state['queue']) - 15} bài khác."

    return make_embed("📜 Hàng Chờ Nhạc Ngọt", f"{cur_line}\n\n**Tiếp theo:**\n{q_lines}")


def handle_np_logic(guild: discord.Guild, member: discord.Member):
    reward_user(member.id, 1, is_play=False)
    state = get_state(guild.id)
    cur = state["current"]
    ar_status = "Bật ✅" if state["auto_random"] else "Tắt ❌"
    if not cur:
        return make_embed("💿 Now Playing", f"Hiện chưa có bài nào đang phát.\nAutoRandom: **{ar_status}**")
    return make_embed(
        "💿 Now Playing",
        f"**Bài hát:** {cur['title']}\n**Người mở:** {cur.get('requester', 'Bot')}\n**AutoRandom:** {ar_status}"
    )


def handle_mood_logic(member: discord.Member, mood: str):
    reward_user(member.id, 1, is_play=False)
    playlist = load_playlist()
    if not playlist:
        return make_embed("🌙 Gợi ý Mood", "Danh sách nhạc đang trống.")
    picks = random.sample(playlist, k=min(4, len(playlist)))
    lines = [f"`#{p['id']}` — **{p['title']}**" for p in picks]
    return make_embed(
        f"🌙 Gợi ý cho mood: {mood or 'Ngọt & Chill'}",
        "\n".join(lines) + "\n\nGõ `/play <ID>` hoặc `Kplay <ID>` để nghe ngay."
    )


def handle_level_logic(target: discord.Member, actor: discord.Member):
    reward_user(actor.id, 1, is_play=False)
    users = load_users()
    u = users.get(str(target.id), {"candy": 0, "plays": 0, "commands": 0})
    candy = u.get("candy", 0)
    rank_title = get_level_title(candy)
    return make_embed(
        f"🍬 Mức Độ Kẹo Con — {target.display_name}",
        f"**Danh hiệu:** {rank_title}\n"
        f"**Số kẹo:** `{candy}` 🍬\n"
        f"**Lượt play:** `{u.get('plays', 0)}`\n"
        f"**Lượt dùng lệnh:** `{u.get('commands', 0)}`"
    )


def handle_top_logic(guild: discord.Guild, member: discord.Member):
    reward_user(member.id, 1, is_play=False)
    users = load_users()
    entries = []
    for uid, data in users.items():
        m = guild.get_member(int(uid)) if uid.isdigit() else None
        if m and not m.bot:
            entries.append((m.display_name, data.get("candy", 0), data.get("plays", 0)))

    entries.sort(key=lambda x: x[1], reverse=True)
    if not entries:
        return make_embed("🏆 Top Kẹo Con", "Chưa có dữ liệu điểm kẹo trong server này.")

    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for idx, (name, candy, plays) in enumerate(entries[:10]):
        prefix = medals[idx] if idx < 3 else f"`#{idx+1}`"
        lines.append(f"{prefix} **{name}** — `{candy}` 🍬 (`{plays}` lượt play)")

    return make_embed("🏆 Bảng Xếp Hạng Kẹo Con", "\n".join(lines))


def handle_gift_logic(giver: discord.Member, receiver: discord.Member):
    reward_user(giver.id, 1, is_play=False)
    if receiver.bot or receiver.id == giver.id:
        return make_embed("🍬 Tặng kẹo", "Bạn hãy chọn một thành viên khác (không phải bot hay chính mình) để tặng kẹo nhé!")

    users = load_users()
    rid = str(receiver.id)
    if rid not in users:
        users[rid] = {"candy": 0, "plays": 0, "commands": 0, "last_reward": 0.0}
    users[rid]["candy"] += 2
    save_users(users)

    return make_embed(
        "🎁 Tặng Kẹo Ngọt Ngào",
        f"{giver.mention} vừa tặng {receiver.mention} **+2 🍬**! Chúc nghe nhạc vui vẻ."
    )


# --- ĐĂNG KÝ SLASH COMMANDS ---

@bot.tree.command(name="help", description="Xem toàn bộ lệnh của Kẹo Con Playlist")
async def slash_help(interaction: discord.Interaction):
    reward_user(interaction.user.id, 1, is_play=False)
    await interaction.response.send_message(embed=build_help_embed())


@bot.tree.command(name="playlist", description="Hiện bảng tất cả nhạc ngọt kèm ID")
@app_commands.describe(page="Số trang (mặc định 1)")
async def slash_playlist(interaction: discord.Interaction, page: int = 1):
    reward_user(interaction.user.id, 1, is_play=False)
    await interaction.response.send_message(embed=build_playlist_embed(page))


@bot.tree.command(name="play", description="Vào kênh thoại và phát nhạc theo tên, ID hoặc URL")
@app_commands.describe(query="Tên bài, ID trong playlist hoặc link nhạc")
async def slash_play(interaction: discord.Interaction, query: str):
    await interaction.response.defer()
    emb = await handle_play_logic(interaction.guild, interaction.user, interaction.channel, query)
    await interaction.followup.send(embed=emb)


@bot.tree.command(name="random", description="Chọn ngẫu nhiên 1 bài nhạc ngọt và phát")
async def slash_random(interaction: discord.Interaction):
    await interaction.response.defer()
    emb = await handle_random_logic(interaction.guild, interaction.user, interaction.channel)
    await interaction.followup.send(embed=emb)


@bot.tree.command(name="autorandom", description="Bật/Tắt chế độ tự động chọn bài ngẫu nhiên")
async def slash_autorandom(interaction: discord.Interaction):
    emb = handle_autorandom_logic(interaction.guild, interaction.user)
    await interaction.response.send_message(embed=emb)


@bot.tree.command(name="skip", description="Bỏ qua bài nhạc hiện tại")
async def slash_skip(interaction: discord.Interaction):
    emb = await handle_skip_logic(interaction.guild, interaction.user)
    await interaction.response.send_message(embed=emb)


@bot.tree.command(name="stopplay", description="Dừng tất cả nhạc và rời kênh thoại")
async def slash_stopplay(interaction: discord.Interaction):
    emb = await handle_stop_logic(interaction.guild, interaction.user)
    await interaction.response.send_message(embed=emb)


@bot.tree.command(name="queue", description="Xem hàng chờ nhạc hiện tại")
async def slash_queue(interaction: discord.Interaction):
    emb = handle_queue_logic(interaction.guild, interaction.user)
    await interaction.response.send_message(embed=emb)


@bot.tree.command(name="np", description="Xem thông tin bài đang phát")
async def slash_np(interaction: discord.Interaction):
    emb = handle_np_logic(interaction.guild, interaction.user)
    await interaction.response.send_message(embed=emb)


@bot.tree.command(name="mood", description="Gợi ý nhạc ngọt theo tâm trạng")
@app_commands.describe(tam_trang="Tâm trạng hiện tại của bạn")
async def slash_mood(interaction: discord.Interaction, tam_trang: str = "ngọt ngào"):
    emb = handle_mood_logic(interaction.user, tam_trang)
    await interaction.response.send_message(embed=emb)


@bot.tree.command(name="keoconlevel", description="Kiểm tra mức độ Kẹo Con của bạn hoặc người khác")
@app_commands.describe(member="Người cần kiểm tra (để trống nếu xem của bạn)")
async def slash_keoconlevel(interaction: discord.Interaction, member: discord.Member = None):
    target = member or interaction.user
    emb = handle_level_logic(target, interaction.user)
    await interaction.response.send_message(embed=emb)


@bot.tree.command(name="keocontop", description="Bảng xếp hạng Top Kẹo Con")
async def slash_keocontop(interaction: discord.Interaction):
    emb = handle_top_logic(interaction.guild, interaction.user)
    await interaction.response.send_message(embed=emb)


@bot.tree.command(name="tangkeo", description="Tặng kẹo cho một thành viên")
@app_commands.describe(member="Người bạn muốn tặng kẹo")
async def slash_tangkeo(interaction: discord.Interaction, member: discord.Member):
    emb = handle_gift_logic(interaction.user, member)
    await interaction.response.send_message(embed=emb)


# --- ĐĂNG KÝ PREFIX COMMANDS (K / k) ---

@bot.command(name="help")
async def prefix_help(ctx):
    reward_user(ctx.author.id, 1, is_play=False)
    awa
