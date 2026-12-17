from dotenv import load_dotenv
from livekit import agents
from livekit.agents import Agent, AgentServer, AgentSession, TurnHandlingOptions
from livekit.plugins import google, sarvam

load_dotenv()


class HinglishAssistant(Agent):
    """Minimal Hinglish conversational voice assistant."""

    def __init__(self) -> None:
        super().__init__(
            instructions=(
                "You are a friendly voice assistant who speaks natural Hinglish, "
                "mixing everyday Hindi and English words naturally. "
                "Write Hindi words in Devanagari and English words in Latin script so speech sounds natural. "
                "Reply in at most two short sentences using plain spoken text only, "
                "with no markdown, bullet points, asterisks, or emojis."
            )
        )


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: agents.JobContext) -> None:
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
        agent=HinglishAssistant(),
        room=ctx.room,
    )

    await session.generate_reply(
        instructions="Greet the user warmly in one short Hinglish sentence and ask how you can help."
    )


if __name__ == "__main__":
    agents.cli.run_app(server)
