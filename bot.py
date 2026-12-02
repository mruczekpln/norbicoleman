import json
from pathlib import Path
import os
import aiohttp
import discord
from discord.ext import commands, tasks
from dotenv import load_dotenv
from discord import app_commands

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
FACEIT_API_KEY = os.getenv("FACEIT_API_KEY")
CHANNEL_ID = int(os.getenv("DISCORD_CHANNEL_ID", "0"))

TARGET_NICKNAME = os.getenv("FACEIT_NICKNAME", "mruczekpln")
TEAM_NORBI = {
    "mruczekpln",
    "Oponeczkaa",
    "D0MI_NB",
    "Jajcobek",
    "Kikla",
    "N3jcikX",
    "voj0088",
    "Goatinh0o"
}

FACEIT_BASE_URL = "https://open.faceit.com/data/v4"

STATE_FILE = Path("state.json")

def calc_pushups(kills: int, deaths: int, assists: int) -> float:
    raw = (deaths * 2) - kills - (assists * 0.5)

    return max(10, raw)

def load_last_match_id() -> str | None:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text()).get("last_match_id")

    return None

def save_last_match_id(match_id: str) -> None:
    STATE_FILE.write_text(json.dumps({"last_match_id": match_id}))

def is_mix_5stack(match_item: dict, target_player_id: str) -> bool:
        teams = match_item.get("teams", {})
        for faction_key in ("faction1", "faction2"):
            players = teams.get(faction_key, {}).get("players", [])
            if any(p.get("player_id") == target_player_id for p in players):
                team_nicknames = {p.get("nickname", "").lower() for p in players}

                print(f"[IS_5_STACK]: nicknames: {team_nicknames}")

                # Musi być 5 graczy i KAŻDY z nich musi być w MIX_PLAYERS
                return len(team_nicknames) == 5 and team_nicknames.issubset(nick.lower() for nick in TEAM_NORBI)
        return False

class NorbiBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)

        self.http_session: aiohttp.ClientSession | None = None
        self.player_id: str | None = None
        self.last_match_id: str | None = load_last_match_id()

    async def setup_hook(self) -> None:
        self.http_session = aiohttp.ClientSession(
            headers={"Authorization": f"Bearer {FACEIT_API_KEY}"}
        )

        self.player_id = await self.fetch_player_id(TARGET_NICKNAME)

        await self.tree.sync()

        self.poll_matches.start()

    async def close(self) -> None:
        if self.http_session:
            await self.http_session.close()

        await super().close()

    async def faceit_get(self, path: str, params: dict | None = None) -> dict:
        assert self.http_session is not None

        async with self.http_session.get(f"{FACEIT_BASE_URL}{path}", params=params) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def fetch_player_id(self, nickname: str) -> str:
        data = await self.faceit_get("/players", params={"nickname": nickname})
        return data["player_id"]


    # BUILD SUMMARY EMBED
    async def build_match_embed(self, match_id: str) -> discord.Embed:
        stats = await self.faceit_get(f"/matches/{match_id}/stats")
        rounds = stats.get("rounds", [])
        if not rounds:
            return discord.Embed(title="Statystyki meczu niedostepne", color=discord.Color.orange())

        # 1. Find which team mruczekpln is on
        target_team_id = None
        for team in rounds[0].get("teams", []):
            if any(p["player_id"] == self.player_id for p in team.get("players", [])):
                target_team_id = team["team_id"]
                break

        players_totals: dict[str, dict] = {}
        maps = []
        last_score = ""
        won_match = False

        # 2. Sum K/D/A across all maps/rounds in the match (handles BO1 & BO3)
        for round in rounds:
            round_stats = round.get("round_stats", {})
            maps.append(round_stats.get("Map", "Unknown"))
            last_score = round_stats.get("Score", "")
            won_match = round_stats.get("Winner") == target_team_id

            for team in round.get("teams", []):
                if team["team_id"] != target_team_id:
                    continue

                for player in team.get("players", []):
                    player_id = player["player_id"]
                    player_stats = player.get("player_stats", {})

                    entry = players_totals.setdefault(
                        player_id, {"nickname": player["nickname"], "k": 0, "d": 0, "a": 0}
                    )

                    entry["k"] += int(player_stats.get("Kills", 0))
                    entry["d"] += int(player_stats.get("Deaths", 0))
                    entry["a"] += int(player_stats.get("Assists", 0))

        # result_text = "WIN" if won_match else "LOSS"
        result_text = "ROZKURWIENI" if won_match else "ODDANE"
        embed_title = "LEDWY WIN WCHUJ" if won_match else "XDDDDD JAK MOZNA TAK ODDAC MECZ" 
        embed_description = f"jebac {"matke oponki" if won_match else "toska, antka wawora, lemonka"}!!"
        color = discord.Color.green() if won_match else discord.Color.brand_red()
        map_str = " / ".join(dict.fromkeys(maps))

        ranked = sorted(
            players_totals.values(),
            key=lambda x: calc_pushups(x["k"], x["d"], x["a"]),
            reverse=True,
        )

        lines = []
        for player in ranked:
            pushups = calc_pushups(player["k"], player["d"], player["a"])
            lines.append(
                f"**{player['nickname']}** `{player['k']}K {player['d']}D {player['a']}A` → **{int(pushups) if pushups.is_integer() else pushups}** pompków"
            )

        embed = discord.Embed(
            # title=f"{map_str} — {result_text} ({last_score})",
            title=embed_title,
            description=(
                "### Nakurwiamy\n" +
                "\n".join(lines)
            ),
            color=color,
            url=f"https://www.faceit.com/en/cs2/room/{match_id}",
        )


        embed.add_field(name="Mapa", value=map_str, inline=True)
        embed.add_field(name="Wynik", value=last_score, inline=True)

        # embed.add_field(name="\u200b", value="### Nakurwiamy \n" + "\n".join(lines) or "Brak danych", inline=False
        embed.set_thumbnail(url=f"attachment://{"juzek" if won_match else "norbi"}.png")

        embed.set_footer(text="team_norbi • wyjebka: +2 | frag: -1 | asysta: -0.5 | min 10pompkow")
        return embed, discord.File("assets/juzek.png", filename="juzek.png") if won_match else discord.File("assets/norbi.png", filename="norbi.png")

    @tasks.loop(seconds=30)
    async def poll_matches(self) -> None:
        if not self.player_id:
            return
        try:
            history = await self.faceit_get(
                f"/players/{self.player_id}/history",
                params={"game": "cs2", "limit": 1},
            )
            items = history.get("items", [])
            if not items:
                return

            newest_id = items[0]["match_id"]

            # First time ever running: save the current match without spamming an old game
            if self.last_match_id is None:
                self.last_match_id = newest_id
                save_last_match_id(newest_id)
                print(f"[Init] Tracking from latest match: {newest_id}")
                return

            # A new match just finished!
            if newest_id != self.last_match_id:
                if not is_mix_5stack(items[0], self.player_id):
                    print(f"[Skip] Mecz {newest_id} to nie był mecz team_norbi") 
                    return

                channel = self.get_channel(CHANNEL_ID) or await self.fetch_channel(CHANNEL_ID)

                embed, file = await self.build_match_embed(newest_id)
                await channel.send(embed=embed, file=file)

                self.last_match_id = newest_id
                save_last_match_id(newest_id)
            else:
                print("[POLL]: Nie ma nowego meczu")

        except Exception as e:
            print(f"[Poll Error] {e}")

    @poll_matches.before_loop
    async def before_poll(self) -> None:
        await self.wait_until_ready()

bot = NorbiBot()

@bot.tree.command(name="mecz", description="Pokazuje ostatniego Faceit'a team_norbi")
@app_commands.describe(index="0 = ostatni, -1 przedostatni itd.")
async def match(
    interaction: discord.Interaction, 
    index: app_commands.Range[int, -49, 0] = 0,
) -> None:
    await interaction.response.defer()
    history = await bot.faceit_get(
        f"/players/{bot.player_id}/history",
        params={"game": "cs2", "limit": 50},
    )
    items = history.get("items", [])

    mix_matches = [m for m in items if is_mix_5stack(m, bot.player_id)]
    pos = abs(index)

    if pos >= len(mix_matches):
        await interaction.followup.send(
            f"Nie ma tylu meczów 5-stacka w ostatnich 50 grach (znaleziono tylko {len(mix_matches)})."
        )
        return

    embed, file = await bot.build_match_embed(items[pos]["match_id"])
    await interaction.followup.send(embed=embed, file=file)

@bot.event
async def on_ready() -> None:
    print(f"Logged in as {bot.user}")


bot.run(DISCORD_TOKEN)