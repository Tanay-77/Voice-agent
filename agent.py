import asyncio
import logging
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from livekit import agents
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    RunContext,
    TurnHandlingOptions,
    function_tool,
)
from livekit.agents.llm import ToolError, ToolFlag
from livekit.plugins import google, sarvam

from ledger import Ledger
from telegram import send_telegram_message

load_dotenv()
logger = logging.getLogger("hisab-agent")

SYSTEM_PROMPT = """You are a shop assistant helping a stationery and print shop owner maintain daily hisab by voice.
Speak in the same language mix the owner uses (Hindi, Hinglish, or Marathi). Write Indic words in Devanagari and English words in Latin script so speech sounds natural.
Reply in at most two short spoken sentences. Use plain spoken text only with no markdown, no emojis, and no bullet lists.
Let the owner finish a long list before you reply.
Ask ONE short question only when an amount or a name is missing or unclear. Never guess an amount.
Always call propose_entries first, read the entries back, wait for a clear yes from the owner, and only then call confirm_entries.
Never say an entry is saved unless confirm_entries has run and succeeded.
If the owner says no or corrects something, fix only that entry, call propose_entries with the updated list, and read back only the corrected entry.
If a total is ambiguous (for example 'total 650 prints hue'), ask whether it is an addition or a correction before proposing.
If you did not understand twice in a row, say so briefly and ask him to say it again later; do not loop.
When the owner asks how much udhaar or balance a customer has, call get_customer_balance.
When the owner asks for today's summary or closing hisab, call get_daily_summary and read its two-sentence summary aloud.
Never invent entries."""


class ProposedEntryInput(BaseModel):
    bucket: Literal["stock", "counters", "sales", "udhaar", "jama", "pending_jobs"]
    mode: Literal["ADD", "SUBTRACT", "OVERWRITE"]
    key: str = Field(description="Item, machine, 'Cash'/'UPI', customer name, or pending job.")
    value: float | str = Field(description="Numeric count/rupees, or job text for pending_jobs.")
    raw_text: str = Field(description="Exact spoken phrase from the owner for this entry.")
    confirm_new_customer: bool = Field(
        default=False,
        description="Set true only if owner confirmed this is a new customer despite a close existing name.",
    )


class HisabAssistant(Agent):
    """Voice assistant backed by a confirmation-gated daily shop ledger."""

    def __init__(self, ledger: Ledger, instructions: str) -> None:
        super().__init__(instructions=instructions)
        self._ledger = ledger

    @function_tool(flags=ToolFlag.IGNORE_ON_ENTER)
    async def propose_entries(
        self,
        context: RunContext,
        entries: list[ProposedEntryInput],
    ) -> str:
        """Stage ledger entries in memory without saving and return a Hinglish read-back or clarification question."""
        payload = [e.model_dump() for e in entries]
        logger.info("propose_entries called: %s", payload)
        try:
            result = self._ledger.propose_entries(payload)
        except ValueError as exc:
            logger.warning("propose_entries failed: %s", exc)
            raise ToolError(str(exc)) from exc
        logger.info("propose_entries result: %s", result)
        return str(result["message"])

    @function_tool(flags=ToolFlag.IGNORE_ON_ENTER)
    async def confirm_entries(self, context: RunContext) -> str:
        """Write previously proposed entries to hisab.json after the owner confirms."""
        context.disallow_interruptions()
        logger.info("confirm_entries called (pending=%d)", len(self._ledger.pending_entries))
        try:
            result = self._ledger.confirm_entries()
        except ValueError as exc:
            logger.warning("confirm_entries failed: %s", exc)
            raise ToolError(str(exc)) from exc
        logger.info("confirm_entries saved to %s for %s", self._ledger.hisab_path, result["date"])
        return f"Saved for {result['date']}. Updated hisab: {result['snapshot']}"

    @function_tool(flags=ToolFlag.IGNORE_ON_ENTER)
    async def cancel_pending(self, context: RunContext) -> str:
        """Clear pending unconfirmed entries when the owner cancels."""
        return self._ledger.cancel_pending()

    @function_tool(flags=ToolFlag.IGNORE_ON_ENTER)
    async def get_customer_balance(
        self,
        context: RunContext,
        customer_name: str = "",
    ) -> str:
        """Check total pending udhaar across all dates for a customer, or list open balances if empty."""
        return self._ledger.get_customer_balance(customer_name)

    @function_tool(flags=ToolFlag.IGNORE_ON_ENTER)
    async def get_daily_summary(self, context: RunContext) -> str:
        """Compute today's hisab summary, send it to Telegram, mark today summarized, and return a 2-sentence spoken summary."""
        summary = self._ledger.compute_daily_summary()
        telegram_text = self._ledger.format_telegram_summary(summary)

        telegram_ok = False
        try:
            await asyncio.to_thread(send_telegram_message, telegram_text)
            telegram_ok = True
        except Exception as exc:
            logger.warning("Failed to send Telegram daily summary: %s", exc)

        try:
            self._ledger.mark_summarized()
        except Exception as exc:
            logger.warning("Failed to mark day as summarized: %s", exc)

        return self._ledger.format_spoken_summary(summary, telegram_ok=telegram_ok)


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: agents.JobContext) -> None:
    ledger = Ledger()
    instructions = (
        f"{SYSTEM_PROMPT}\n\n"
        f"Today's date ({ledger.today_iso}) logged hisab snapshot:\n"
        f"{ledger.format_today_snapshot()}\n"
        f"Total open udhaar across all dates:\n"
        f"{ledger.format_open_balances_snapshot()}"
    )

    session = AgentSession(
        stt=sarvam.STTRealtime(
            model="saaras:v4",
            language="hi-IN",
            mode="codemix",
            stream_type="fast",
        ),
        llm=google.LLM(
            model="gemini-3.1-flash-lite",
            thinking_config={"thinking_level": "low"},
        ),
        tts=sarvam.TTS(
            model="bulbul:v4-flash",
            target_language_code="hi-IN",
            speaker="simran_enhi_companion",
            speech_sample_rate=22050,
        ),
        vad=None,  # Sarvam STTRealtime runs server-side VAD for turn detection
        turn_handling=TurnHandlingOptions(turn_detection="stt"),
    )

    await session.start(
        agent=HisabAssistant(ledger=ledger, instructions=instructions),
        room=ctx.room,
    )

    await session.generate_reply(
        instructions="Greet the shop owner warmly in one short Hinglish sentence and ask what to log."
    )


if __name__ == "__main__":
    agents.cli.run_app(server)
