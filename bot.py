import os
import json
import asyncio
import requests
import discord
from discord.ext import commands
from discord import app_commands
from dotenv import load_dotenv
from datetime import timedelta, datetime


# -----------------------------
# ENV + BOT SETUP
# -----------------------------
load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)
LOG_CHANNEL_NAME = "﹒💧ノbandit-logs﹕-📪"

# -----------------------------
# DATA STORAGE (WARNINGS + CASES)
# -----------------------------
WARNINGS_FILE = "warnings.json"
CASES_FILE = "cases.json"

if os.path.exists(WARNINGS_FILE):
    with open(WARNINGS_FILE, "r") as f:
        warnings = json.load(f)
else:
    warnings = {}

if os.path.exists(CASES_FILE):
    with open(CASES_FILE, "r") as f:
        data = json.load(f)
        case_counter = data.get("case_counter", 0)
else:
    case_counter = 0

def save_warnings():
    with open(WARNINGS_FILE, "w") as f:
        json.dump(warnings, f, indent=4)

def save_cases():
    with open(CASES_FILE, "w") as f:
        json.dump({"case_counter": case_counter}, f, indent=4)

def next_case_id():
    global case_counter
    case_counter += 1
    save_cases()
    return case_counter

# -----------------------------
# HELPERS
# -----------------------------
def get_log_channel(guild: discord.Guild):
    return discord.utils.get(guild.channels, name=LOG_CHANNEL_NAME)

async def send_dm(member: discord.Member, title: str, description: str):
    try:
        embed = discord.Embed(
            title=title,
            description=description,
            color=discord.Color.from_str("#90dbf4")
        )
        embed.set_footer(text="This is an automated moderation notice.")
        await member.send(embed=embed)
    except Exception:
        # User has DMs closed or blocked the bot; ignore silently
        pass

async def send_modlog(
    guild: discord.Guild,
    moderator: discord.abc.User,
    action: str,
    member: discord.Member,
    reason: str,
    case_id: int
):
    channel = get_log_channel(guild)
    if channel is None:
        return

    embed = discord.Embed(
        title=f"Case #{case_id} • {action}",
        color=discord.Color.from_str("#a3c4f3"),
        timestamp=datetime.utcnow()
    )
    embed.add_field(name="User", value=f"{member} (`{member.id}`)", inline=False)
    embed.add_field(name="Moderator", value=f"{moderator} (`{moderator.id}`)", inline=False)
    embed.add_field(name="Reason", value=reason or "No reason provided", inline=False)
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text="Bandit Moderation • Pastel Blue")

    await channel.send(embed=embed)

# -----------------------------
# READY EVENT
# -----------------------------
@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"Logged in as {bot.user}")
    print("Slash commands synced.")
    print("Moderation bot online.")

# -----------------------------
# REASON SET (R2 - PROFESSIONAL)
# -----------------------------
REASON_CHOICES = [
    ("Spam / Flooding", "Spam / Flooding"),
    ("Harassment / Toxicity", "Harassment / Toxicity"),
    ("Rule Violation", "Rule Violation"),
    ("NSFW Content", "NSFW Content"),
    ("Ignoring Staff", "Ignoring Staff"),
    ("Custom Reason", "Custom Reason"),
]

# -----------------------------
# MODAL FOR CUSTOM REASON
# -----------------------------
class CustomReasonModal(discord.ui.Modal, title="Custom Moderation Reason"):
    reason = discord.ui.TextInput(
        label="Reason",
        style=discord.TextStyle.paragraph,
        placeholder="Describe the reason for this action...",
        required=True,
        max_length=300
    )

    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    async def on_submit(self, interaction: discord.Interaction):
        await self._callback(interaction, str(self.reason))

# -----------------------------
# CONFIRMATION VIEW
# -----------------------------
class ConfirmView(discord.ui.View):
    def __init__(self, on_confirm, on_cancel):
        super().__init__(timeout=30)
        self.on_confirm = on_confirm
        self.on_cancel = on_cancel

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(view=self)
        await self.on_confirm(interaction)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content="❌ Action cancelled.", view=self)
        if self.on_cancel:
            await self.on_cancel(interaction)

# -----------------------------
# MOD PANEL VIEW
# -----------------------------
class ModPanel(discord.ui.View):
    def __init__(self, target: discord.Member):
        super().__init__(timeout=120)
        self.target = target
        self.selected_reason = None

        options = [
            discord.SelectOption(label=label, value=value, description=value)
            for label, value in REASON_CHOICES
        ]

        self.reason_select = discord.ui.Select(
            placeholder="Select a moderation reason...",
            min_values=1,
            max_values=1,
            options=options
        )
        self.reason_select.callback = self.on_reason_select
        self.add_item(self.reason_select)

    async def on_reason_select(self, interaction: discord.Interaction):
        self.selected_reason = self.reason_select.values[0]
        await interaction.response.send_message(
            f"✅ Reason selected: **{self.selected_reason}**",
            ephemeral=True
        )

    async def _get_reason(self, interaction: discord.Interaction):
        if self.selected_reason == "Custom Reason":
            async def after_modal(inter: discord.Interaction, custom_reason: str):
                self.selected_reason = custom_reason
                await inter.response.send_message(
                    f"✅ Custom reason set: **{custom_reason}**",
                    ephemeral=True
                )
            await interaction.response.send_modal(CustomReasonModal(after_modal))
            return None
        if not self.selected_reason:
            return "No reason provided"
        return self.selected_reason

    async def _confirm_action(self, interaction: discord.Interaction, action_name: str, perform_action):
        reason = await self._get_reason(interaction)
        if reason is None:
            return

        async def on_confirm(inter: discord.Interaction):
            case_id = next_case_id()
            moderator = inter.user
            guild = inter.guild

            if action_name == "Warn":
                user_id = str(self.target.id)
                warnings.setdefault(user_id, []).append(reason)
                save_warnings()

                await send_dm(
                    self.target,
                    f"You have been warned in {guild.name}",
                    f"**Action:** Warn\n**Reason:** {reason}\n**Case ID:** #{case_id}"
                )

            await perform_action(inter, reason, case_id)

        async def on_cancel(inter: discord.Interaction):
            pass

        view = ConfirmView(on_confirm, on_cancel)
        await interaction.response.send_message(
            f"⚠️ Are you sure you want to **{action_name.lower()}** {self.target.mention}?",
            view=view,
            ephemeral=True
        )

    @discord.ui.button(label="Warn", style=discord.ButtonStyle.primary)
    async def warn_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.moderate_members:
            return await interaction.response.send_message("You lack permission to warn.", ephemeral=True)

        async def perform(inter: discord.Interaction, reason: str, case_id: int):
            guild = inter.guild
            await inter.followup.send(
                f"⚠️ {self.target.mention} has been **warned**.\nReason: **{reason}**\nCase: `#{case_id}`",
                ephemeral=True
            )
            await send_modlog(guild, inter.user, "Warn", self.target, reason, case_id)

        await self._confirm_action(interaction, "Warn", perform)

    @discord.ui.button(label="Timeout 10m", style=discord.ButtonStyle.secondary)
    async def timeout_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.moderate_members:
            return await interaction.response.send_message("You lack permission to timeout.", ephemeral=True)

        async def perform(inter: discord.Interaction, reason: str, case_id: int):
            until = discord.utils.utcnow() + timedelta(minutes=10)
            await self.target.edit(timed_out_until=until)

            guild = inter.guild
            await send_dm(
                self.target,
                f"You have been timed out in {guild.name}",
                f"**Duration:** 10 minutes\n**Reason:** {reason}\n**Case ID:** #{case_id}"
            )

            await inter.followup.send(
                f"🧊 {self.target.mention} has been **timed out** for 10 minutes.\nReason: **{reason}**\nCase: `#{case_id}`",
                ephemeral=True
            )
            await send_modlog(guild, inter.user, "Timeout (10m)", self.target, reason, case_id)

        await self._confirm_action(interaction, "Timeout", perform)

    @discord.ui.button(label="Kick", style=discord.ButtonStyle.danger)
    async def kick_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.kick_members:
            return await interaction.response.send_message("You lack permission to kick.", ephemeral=True)

        async def perform(inter: discord.Interaction, reason: str, case_id: int):
            guild = inter.guild

            await send_dm(
                self.target,
                f"You have been kicked from {guild.name}",
                f"**Reason:** {reason}\n**Case ID:** #{case_id}"
            )

            await self.target.kick(reason=reason)
            await inter.followup.send(
                f"👢 {self.target.mention} has been **kicked**.\nReason: **{reason}**\nCase: `#{case_id}`",
                ephemeral=True
            )
            await send_modlog(guild, inter.user, "Kick", self.target, reason, case_id)

        await self._confirm_action(interaction, "Kick", perform)

    @discord.ui.button(label="Ban", style=discord.ButtonStyle.danger)
    async def ban_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.user.guild_permissions.ban_members:
            return await interaction.response.send_message("You lack permission to ban.", ephemeral=True)

        async def perform(inter: discord.Interaction, reason: str, case_id: int):
            guild = inter.guild

            await send_dm(
                self.target,
                f"You have been banned from {guild.name}",
                f"**Reason:** {reason}\n**Case ID:** #{case_id}"
            )

            await self.target.ban(reason=reason)
            await inter.followup.send(
                f"🔨 {self.target.mention} has been **banned**.\nReason: **{reason}**\nCase: `#{case_id}`",
                ephemeral=True
            )
            await send_modlog(guild, inter.user, "Ban", self.target, reason, case_id)

        await self._confirm_action(interaction, "Ban", perform)

# -----------------------------
# SLASH COMMANDS
# -----------------------------
@bot.tree.command(name="staff", description="Ping the support team role.")
async def staff_slash(interaction: discord.Interaction):
    support_role = discord.utils.find(
        lambda r: "support" in r.name.lower(),
        interaction.guild.roles
    )

    if support_role:
        await interaction.response.send_message(
            f"{support_role.mention} User needs help!",
            ephemeral=False
        )
    else:
        await interaction.response.send_message(
            "⚠️ Support Team role not found. Please ping the owner.",
            ephemeral=True
        )

@bot.tree.command(name="warn", description="Warn a member.")
@app_commands.checks.has_permissions(moderate_members=True)
async def warn_slash(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
    case_id = next_case_id()
    user_id = str(member.id)
    warnings.setdefault(user_id, []).append(reason)
    save_warnings()

    await send_dm(
        member,
        f"You have been warned in {interaction.guild.name}",
        f"**Reason:** {reason}\n**Case ID:** #{case_id}"
    )

    await interaction.response.send_message(
        f"⚠️ {member.mention} has been **warned**.\nReason: **{reason}**\nCase: `#{case_id}`",
        ephemeral=True
    )
    await send_modlog(interaction.guild, interaction.user, "Warn", member, reason, case_id)

@bot.tree.command(name="warnings", description="View a member's warnings.")
@app_commands.checks.has_permissions(moderate_members=True)
async def warnings_slash(interaction: discord.Interaction, member: discord.Member):
    user_id = str(member.id)
    user_warnings = warnings.get(user_id, [])

    if not user_warnings:
        return await interaction.response.send_message(
            f"{member.mention} has **no warnings**.",
            ephemeral=True
        )

    description = "\n".join(
        [f"**{i+1}.** {w}" for i, w in enumerate(user_warnings)]
    )

    embed = discord.Embed(
        title=f"Warnings for {member}",
        description=description,
        color=discord.Color.from_str("#90dbf4")
    )
    embed.set_thumbnail(url=member.display_avatar.url)

    await interaction.response.send_message(embed=embed, ephemeral=True)

@bot.tree.command(name="clearwarns", description="Clear all warnings for a member.")
@app_commands.checks.has_permissions(moderate_members=True)
async def clearwarns_slash(interaction: discord.Interaction, member: discord.Member):
    user_id = str(member.id)
    if user_id in warnings:
        warnings[user_id] = []
        save_warnings()

    case_id = next_case_id()
    await interaction.response.send_message(
        f"🧹 Cleared all warnings for {member.mention}. Case: `#{case_id}`",
        ephemeral=True
    )
    await send_modlog(interaction.guild, interaction.user, "Clear Warns", member, "All warnings cleared", case_id)

@bot.tree.command(name="kick", description="Kick a member from the server.")
@app_commands.checks.has_permissions(kick_members=True)
async def kick_slash(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
    case_id = next_case_id()

    await send_dm(
        member,
        f"You have been kicked from {interaction.guild.name}",
        f"**Reason:** {reason}\n**Case ID:** #{case_id}"
    )

    await member.kick(reason=reason)
    await interaction.response.send_message(
        f"👢 {member.mention} has been **kicked**.\nReason: **{reason}**\nCase: `#{case_id}`",
        ephemeral=True
    )
    await send_modlog(interaction.guild, interaction.user, "Kick", member, reason, case_id)

@bot.tree.command(name="ban", description="Ban a member from the server.")
@app_commands.checks.has_permissions(ban_members=True)
async def ban_slash(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
    case_id = next_case_id()

    await send_dm(
        member,
        f"You have been banned from {interaction.guild.name}",
        f"**Reason:** {reason}\n**Case ID:** #{case_id}"
    )

    await member.ban(reason=reason)
    await interaction.response.send_message(
        f"🔨 {member.mention} has been **banned**.\nReason: **{reason}**\nCase: `#{case_id}`",
        ephemeral=True
    )
    await send_modlog(interaction.guild, interaction.user, "Ban", member, reason, case_id)

@bot.tree.command(name="timeout", description="Timeout a member for X minutes.")
@app_commands.checks.has_permissions(moderate_members=True)
async def timeout_slash(interaction: discord.Interaction, member: discord.Member, minutes: int):
    case_id = next_case_id()
    until = discord.utils.utcnow() + timedelta(minutes=minutes)
    await member.edit(timed_out_until=until)

    await send_dm(
        member,
        f"You have been timed out in {interaction.guild.name}",
        f"**Duration:** {minutes} minutes\n**Case ID:** #{case_id}"
    )

    await interaction.response.send_message(
        f"🧊 {member.mention} has been **timed out** for {minutes} minutes.\nCase: `#{case_id}`",
        ephemeral=True
    )
    await send_modlog(interaction.guild, interaction.user, "Timeout", member, f"{minutes} minutes", case_id)

@bot.tree.command(name="modpanel", description="Open the moderation panel for a user.")
@app_commands.checks.has_permissions(moderate_members=True)
async def modpanel(interaction: discord.Interaction, member: discord.Member):
    embed = discord.Embed(
        title="Moderation Panel",
        description=f"Manage actions for {member.mention}",
        color=discord.Color.from_str("#a3c4f3")
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text="Select a reason, then choose an action.")

    view = ModPanel(member)
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

# -----------------------------
# RUN BOT
# -----------------------------
bot.run(TOKEN)

