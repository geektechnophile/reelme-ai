import { describe, expect, it } from "vitest";
import {
  type PeerConnectionLike,
  type SessionState,
  type SignalingMessage,
  WebRtcPeerSession,
} from "./peerSession.js";

class FakeChannel {
  sent: SignalingMessage[] = [];
  closed = false;
  private messageHandler: ((message: SignalingMessage) => void) | null = null;
  private closeHandler: ((reason: string) => void) | null = null;

  send(message: SignalingMessage): void {
    this.sent.push(message);
  }

  close(): void {
    this.closed = true;
  }

  onMessage(handler: (message: SignalingMessage) => void): void {
    this.messageHandler = handler;
  }

  onClose(handler: (reason: string) => void): void {
    this.closeHandler = handler;
  }

  emit(message: SignalingMessage): void {
    this.messageHandler?.(message);
  }

  emitClose(reason: string): void {
    this.closeHandler?.(reason);
  }
}

class FakePeer implements PeerConnectionLike {
  connectionState = "new";
  ontrack: ((event: { streams: MediaStream[] }) => void) | null = null;
  onicecandidate: ((event: { candidate: RTCIceCandidateInit | null }) => void) | null = null;
  onconnectionstatechange: (() => void) | null = null;
  remoteDescriptions: string[] = [];
  candidates: RTCIceCandidateInit[] = [];
  iceRestarts = 0;
  closed = false;
  transceivers = 0;

  addTransceiver(): void {
    this.transceivers += 1;
  }

  async createOffer(): Promise<{ type: string; sdp: string }> {
    return { type: "offer", sdp: "v=0 fake-offer" };
  }

  async setLocalDescription(): Promise<void> {}

  async setRemoteDescription(description: { type: string; sdp: string }): Promise<void> {
    this.remoteDescriptions.push(description.sdp);
  }

  async addIceCandidate(candidate: RTCIceCandidateInit): Promise<void> {
    this.candidates.push(candidate);
  }

  restartIce(): void {
    this.iceRestarts += 1;
  }

  close(): void {
    this.closed = true;
  }
}

function build(options?: { maxIceRestarts?: number }) {
  const channel = new FakeChannel();
  const peer = new FakePeer();
  const states: SessionState[] = [];
  const streams: MediaStream[] = [];
  const session = new WebRtcPeerSession({
    channel,
    createPeer: () => peer,
    onState: (state) => states.push(state),
    onRemoteStream: (stream) => streams.push(stream),
    ...(options?.maxIceRestarts === undefined ? {} : { maxIceRestarts: options.maxIceRestarts }),
  });
  return { channel, peer, states, streams, session };
}

describe("WebRtcPeerSession", () => {
  it("negotiates a recvonly video offer over the signalling channel", async () => {
    const { channel, peer, session } = build();
    await session.start();

    expect(peer.transceivers).toBe(1);
    expect(channel.sent).toEqual([{ type: "offer", sdp: "v=0 fake-offer" }]);
    expect(session.currentState).toBe("negotiating");
  });

  it("applies the remote answer and trickles candidates", async () => {
    const { channel, peer, session } = build();
    await session.start();

    channel.emit({ type: "answer", sdp: "v=0 answer" });
    channel.emit({ type: "candidate", candidate: { candidate: "candidate:1" } });
    await Promise.resolve();

    expect(peer.remoteDescriptions).toEqual(["v=0 answer"]);
    expect(peer.candidates).toHaveLength(1);
  });

  it("attaches the remote stream and reports connected", async () => {
    const { peer, streams, states, session } = build();
    await session.start();

    const stream = { id: "stream-1" } as unknown as MediaStream;
    peer.ontrack?.({ streams: [stream] });

    expect(streams[0]).toBe(stream);
    expect(session.currentState).toBe("connected");
    expect(states).toContain("connected");
  });

  it("restarts ICE once on failure, then gives up deterministically", async () => {
    const { peer, session } = build({ maxIceRestarts: 1 });
    await session.start();

    peer.connectionState = "failed";
    peer.onconnectionstatechange?.();
    expect(peer.iceRestarts).toBe(1);
    expect(session.currentState).toBe("negotiating");

    peer.connectionState = "failed";
    peer.onconnectionstatechange?.();
    expect(session.restartCount).toBe(1);
    expect(session.currentState).toBe("failed");
  });

  it("fails the session when signalling drops", async () => {
    const { channel, peer, session } = build();
    await session.start();
    channel.emitClose("1006");
    expect(session.currentState).toBe("failed");
    expect(peer.closed).toBe(true);
    expect(channel.closed).toBe(true);
  });

  it("sends a bye and closes the peer exactly once", async () => {
    const { channel, peer, session } = build();
    await session.start();
    session.close();
    session.close();

    expect(channel.sent.at(-1)).toEqual({ type: "bye", reason: "operator_closed" });
    expect(peer.closed).toBe(true);
    expect(session.currentState).toBe("closed");
  });
});
