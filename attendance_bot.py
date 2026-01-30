import discord
from discord import app_commands
from discord.ext import commands
from datetime import datetime
import os
import requests

SHEETS_WEBAPP_URL ="https://script.google.com/macros/s/AKfycbyQ1QMjSLmUxrgDkCmrtjTqGjkjX3tWPPik8sRe0B5Qpezsco-O7qYspsGloV7U_mip8A/exec" # هتحطه في CMD
SHEETS_SECRET = "neurotech"           # نفس SECRET بتاع Apps Script

TOKEN = "MTQ2NDYxMzEzMDkwNTcxNDc2MQ.GC40QU.mXGfL4nNOBkJydT_binHMYQEVD9k8vSKPFPVi0"

GUILD_ID = 1317861073042411521  # حط رقم السيرفر هنا لو عايز تزامن فوري، أو سيبه None
ALLOWED_ROLE = "staff"
ALLOWED_CHANNEL = "check-in-out"

intents = discord.Intents.default()
intents.members = True  # علشان نقرأ Roles

# =============================
# Helpers
# =============================
def now():
    return datetime.now()

def fmt(t: datetime) -> str:
    return t.strftime("%H:%M:%S")

def has_access(interaction: discord.Interaction) -> bool:
    # Channel restriction
    if interaction.channel is None or interaction.channel.name != ALLOWED_CHANNEL:
        return False

    # Role restriction
    member = interaction.user
    if not isinstance(member, discord.Member):
        return False

    return any(r.name.lower() == ALLOWED_ROLE.lower() for r in member.roles)

def post_to_sheet(payload: dict):
    """Append a row to Google Sheet via Apps Script Web App"""
    if not SHEETS_WEBAPP_URL or not SHEETS_SECRET:
        print("Sheets: Missing SHEETS_WEBAPP_URL or SHEETS_SECRET")
        # لو مش متظبطين، متكسرش البوت
        return

    payload["secret"] = SHEETS_SECRET
    try:
        r = requests.post(SHEETS_WEBAPP_URL, json=payload, timeout=10)
        # Debug optional:
        print("Sheets:", r.status_code, r.text)
    except Exception as e:
        print("Sheets POST failed:", e)

# =============================
# Bot Client
# =============================
class AttendanceBot(discord.Client):
    def __init__(self):
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.sessions = {}  # user_id -> {in, break_start, break_seconds}

    async def setup_hook(self):
        # Sync commands (fast sync to a specific guild)
        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

client = AttendanceBot()

# =============================
# Slash Commands
# =============================
@client.tree.command(name="in", description="Check in (start work)")
async def checkin(interaction: discord.Interaction):
    if not has_access(interaction):
        return await interaction.response.send_message(
            "❌ مش مسموح. استخدم الأمر داخل #check-in-out ولازم يكون عندك Role: staff",
            ephemeral=True
        )

    uid = interaction.user.id
    in_time = now()

    client.sessions[uid] = {
        "in": in_time,
        "break_start": None,
        "break_seconds": 0
    }

    await interaction.response.send_message(
        f"🟢 {interaction.user.display_name} IN at {fmt(in_time)}"
    )

    # Log to Google Sheet (IN)
    post_to_sheet({
        "date": in_time.strftime("%Y-%m-%d"),
        "employee": interaction.user.display_name,
        "discord_user_id": str(uid),
        "in_time": fmt(in_time),
        "out_time": "",
        "break_minutes": 0,
        "work_minutes": "",
        "channel": interaction.channel.name,
        "notes": "IN"
    })

@client.tree.command(name="break", description="Start break")
async def start_break(interaction: discord.Interaction):
    if not has_access(interaction):
        return await interaction.response.send_message("❌ مش مسموح", ephemeral=True)

    uid = interaction.user.id
    s = client.sessions.get(uid)

    if not s:
        return await interaction.response.send_message("⚠️ لازم تعمل /in الأول", ephemeral=True)
    if s["break_start"] is not None:
        return await interaction.response.send_message("⚠️ إنت بالفعل على break", ephemeral=True)

    s["break_start"] = now()
    await interaction.response.send_message(
        f"🟡 {interaction.user.display_name} BREAK started at {fmt(s['break_start'])}"
    )

    # (اختياري) Log break start
    post_to_sheet({
        "date": datetime.now().strftime("%Y-%m-%d"),
        "employee": interaction.user.display_name,
        "discord_user_id": str(uid),
        "in_time": fmt(s["in"]),
        "out_time": "",
        "break_minutes": "",
        "work_minutes": "",
        "channel": interaction.channel.name,
        "notes": "BREAK_START"
    })

@client.tree.command(name="back", description="Back from break")
async def back_from_break(interaction: discord.Interaction):
    if not has_access(interaction):
        return await interaction.response.send_message("❌ مش مسموح", ephemeral=True)

    uid = interaction.user.id
    s = client.sessions.get(uid)

    if not s or s["break_start"] is None:
        return await interaction.response.send_message("⚠️ إنت مش على break", ephemeral=True)

    delta = now() - s["break_start"]
    s["break_seconds"] += delta.total_seconds()
    s["break_start"] = None

    mins = int(delta.total_seconds() // 60)
    await interaction.response.send_message(
        f"🟢 {interaction.user.display_name} BACK (break {mins} min)"
    )

    # (اختياري) Log back
    post_to_sheet({
        "date": datetime.now().strftime("%Y-%m-%d"),
        "employee": interaction.user.display_name,
        "discord_user_id": str(uid),
        "in_time": fmt(s["in"]),
        "out_time": "",
        "break_minutes": mins,
        "work_minutes": "",
        "channel": interaction.channel.name,
        "notes": "BREAK_END"
    })

@client.tree.command(name="out", description="Check out (end work) and calculate hours")
async def checkout(interaction: discord.Interaction):
    if not has_access(interaction):
        return await interaction.response.send_message("❌ مش مسموح", ephemeral=True)

    uid = interaction.user.id
    s = client.sessions.get(uid)

    if not s:
        return await interaction.response.send_message("⚠️ لازم تعمل /in الأول", ephemeral=True)
    if s["break_start"] is not None:
        return await interaction.response.send_message("⚠️ لازم تعمل /back قبل /out", ephemeral=True)

    out_time = now()
    total_seconds = (out_time - s["in"]).total_seconds()
    work_seconds = total_seconds - s["break_seconds"]

    work_minutes = int(work_seconds // 60)
    break_mins = int(s["break_seconds"] // 60)

    hours = work_minutes // 60
    mins = work_minutes % 60

    # Log to Google Sheet (OUT) BEFORE deleting the session
    post_to_sheet({
        "date": out_time.strftime("%Y-%m-%d"),
        "employee": interaction.user.display_name,
        "discord_user_id": str(uid),
        "in_time": fmt(s["in"]),
        "out_time": fmt(out_time),
        "break_minutes": break_mins,
        "work_minutes": work_minutes,
        "channel": interaction.channel.name,
        "notes": "OUT"
    })

    # remove session
    del client.sessions[uid]

    await interaction.response.send_message(
        f"🔴 {interaction.user.display_name} OUT at {fmt(out_time)}\n"
        f"🧮 Work: {hours}h {mins}m | Break: {break_mins}m"
    )

# =============================
# Run
# =============================
if not TOKEN:
    raise RuntimeError("DISCORD_BOT_TOKEN is not set")

client.run(TOKEN)
