import { NextResponse } from "next/server";
import { AccessToken, type VideoGrant } from "livekit-server-sdk";

export async function POST() {
  const url = process.env.LIVEKIT_URL;
  const apiKey = process.env.LIVEKIT_API_KEY;
  const apiSecret = process.env.LIVEKIT_API_SECRET;

  if (!url || !apiKey || !apiSecret) {
    return NextResponse.json(
      { error: "LiveKit environment variables are not configured." },
      { status: 500 }
    );
  }

  const roomName = `khata-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
  const identity = `shop-${crypto.randomUUID().slice(0, 8)}`;

  const at = new AccessToken(apiKey, apiSecret, {
    identity,
    ttl: "1h",
  });

  const grant: VideoGrant = {
    room: roomName,
    roomJoin: true,
    canPublish: true,
    canSubscribe: true,
    canPublishData: true,
  };
  at.addGrant(grant);

  // agent.py uses @server.rtc_session() without agent_name, so LiveKit
  // automatically dispatches the agent when the client joins the room.
  const token = await at.toJwt();

  return NextResponse.json({ token, url });
}
