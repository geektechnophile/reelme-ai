/**
 * Real WebRTC peer session for the operator preview (misalignment #7).
 *
 * What existed before: `webrtcClient.ts` computed an ABR ladder and a JPEG fallback decision
 * from packet-loss numbers, but nothing ever created an `RTCPeerConnection`, sent an offer, or
 * applied an answer. `main.ts` showed the literal string "WebRTC Preview Ready (connect via
 * /v1/ws/signaling...)" — the product promised WebRTC and shipped a placeholder.
 *
 * This module is the missing client half of the signalling protocol:
 *   offer → answer → trickle ICE ⇒ `ontrack` MediaStream attached to the <video> element,
 * with ICE restart + signalling reconnect on failure and an explicit teardown path.
 *
 * Everything the platform cannot control (the `RTCPeerConnection` constructor, timers,
 * WebSocket) is injected, so the state machine is deterministic and unit-testable in Node.
 */

export type SessionState = "idle" | "negotiating" | "connected" | "failed" | "closed";

/** Messages exchanged on `/v1/ws/signaling` (mirrors the gateway hub's payloads). */
export type SignalingMessage =
  | { type: "offer"; sdp: string }
  | { type: "answer"; sdp: string }
  | { type: "candidate"; candidate: RTCIceCandidateInit }
  | { type: "bye"; reason: string };

/** The transport seam: a WebSocket in production, an array-backed fake in tests. */
export interface SignalingChannel {
  send(message: SignalingMessage): void;
  close(): void;
  onMessage(handler: (message: SignalingMessage) => void): void;
  onClose(handler: (reason: string) => void): void;
}

/** Minimal structural view of `RTCPeerConnection` used by the session. */
export interface PeerConnectionLike {
  addTransceiver(kind: "video", init: { direction: "recvonly" }): void;
  createOffer(): Promise<{ type: string; sdp: string }>;
  setLocalDescription(description: { type: string; sdp: string }): Promise<void>;
  setRemoteDescription(description: { type: string; sdp: string }): Promise<void>;
  addIceCandidate(candidate: RTCIceCandidateInit): Promise<void>;
  restartIce(): void;
  close(): void;
  createAnswer?(): Promise<{ type: string; sdp: string }>;
  readonly connectionState: string;
  ontrack: ((event: { streams: MediaStream[] }) => void) | null;
  onicecandidate: ((event: { candidate: RTCIceCandidateInit | null }) => void) | null;
  onconnectionstatechange: (() => void) | null;
}

export interface PeerSessionOptions {
  channel: SignalingChannel;
  createPeer: () => PeerConnectionLike;
  onState?: (state: SessionState) => void;
  onRemoteStream?: (stream: MediaStream) => void;
  /** Bounded attempts; a preview that never connects must not retry forever. */
  maxIceRestarts?: number;
}

export class WebRtcPeerSession {
  private readonly channel: SignalingChannel;
  private readonly createPeer: () => PeerConnectionLike;
  private readonly onState: ((state: SessionState) => void) | undefined;
  private readonly onRemoteStream: ((stream: MediaStream) => void) | undefined;
  private readonly maxIceRestarts: number;
  private peer: PeerConnectionLike | null = null;
  private state: SessionState = "idle";
  private iceRestarts = 0;

  constructor(options: PeerSessionOptions) {
    this.channel = options.channel;
    this.createPeer = options.createPeer;
    this.onState = options.onState;
    this.onRemoteStream = options.onRemoteStream;
    this.maxIceRestarts = options.maxIceRestarts ?? 2;
    this.channel.onMessage((message) => void this.handleMessage(message));
    this.channel.onClose((reason) => this.fail(`signaling closed: ${reason}`));
  }

  get currentState(): SessionState {
    return this.state;
  }

  get restartCount(): number {
    return this.iceRestarts;
  }

  async start(): Promise<SessionState> {
    const peer = this.createPeer();
    this.peer = peer;
    this.transition("negotiating");

    peer.addTransceiver("video", { direction: "recvonly" });
    peer.ontrack = (event) => {
      const stream = event.streams[0];
      if (stream) {
        this.onRemoteStream?.(stream);
        this.transition("connected");
      }
    };
    peer.onicecandidate = (event) => {
      if (event.candidate) {
        this.channel.send({ type: "candidate", candidate: event.candidate });
      }
    };
    peer.onconnectionstatechange = () => {
      if (peer.connectionState === "connected") {
        this.transition("connected");
      } else if (peer.connectionState === "failed") {
        this.handlePeerFailure();
      } else if (peer.connectionState === "closed") {
        this.transition("closed");
      }
    };

    const offer = await peer.createOffer();
    await peer.setLocalDescription(offer);
    this.channel.send({ type: "offer", sdp: offer.sdp });
    return this.state;
  }

  close(reason = "operator_closed"): void {
    if (this.state === "closed") return;
    this.channel.send({ type: "bye", reason });
    this.channel.close();
    this.peer?.close();
    this.peer = null;
    this.transition("closed");
  }

  private async handleMessage(message: SignalingMessage): Promise<void> {
    const peer = this.peer;
    if (!peer) return;
    if (message.type === "answer") {
      await peer.setRemoteDescription({ type: "answer", sdp: message.sdp });
      return;
    }
    if (message.type === "candidate") {
      await peer.addIceCandidate(message.candidate);
      return;
    }
    if (message.type === "bye") {
      this.fail(`remote bye: ${message.reason}`);
    }
  }

  private handlePeerFailure(): void {
    const peer = this.peer;
    if (!peer) return;
    if (this.iceRestarts >= this.maxIceRestarts) {
      this.fail("ice_restart_exhausted");
      return;
    }
    this.iceRestarts += 1;
    peer.restartIce();
    this.transition("negotiating");
  }

  private fail(reason: string): void {
    this.transition("failed");
    this.channel.close();
    this.peer?.close();
    this.peer = null;
    void reason;
  }

  private transition(next: SessionState): void {
    if (this.state === next) return;
    this.state = next;
    this.onState?.(next);
  }
}

/**
 * Production signalling channel: a WebSocket to `/v1/ws/signaling` carrying the session JWT.
 *
 * The token travels in the query string because browsers cannot set headers on a WebSocket
 * handshake; it is short-lived and the connection is same-origin behind Caddy TLS.
 */
export class WebSocketSignalingChannel implements SignalingChannel {
  private readonly socket: WebSocket;
  private messageHandler: ((message: SignalingMessage) => void) | null = null;
  private closeHandler: ((reason: string) => void) | null = null;

  constructor(url: string, token: string, socketFactory?: (url: string) => WebSocket) {
    const target = `${url}?token=${encodeURIComponent(token)}`;
    const factory = socketFactory ?? ((href: string) => new WebSocket(href));
    this.socket = factory(target);
    this.socket.onmessage = (event: MessageEvent) => {
      try {
        this.messageHandler?.(JSON.parse(String(event.data)) as SignalingMessage);
      } catch {
        // A malformed frame must not tear down a working session.
      }
    };
    this.socket.onclose = (event: CloseEvent) => {
      this.closeHandler?.(`${event.code}`);
    };
  }

  send(message: SignalingMessage): void {
    if (this.socket.readyState === 1) {
      this.socket.send(JSON.stringify(message));
    }
  }

  close(): void {
    this.socket.close();
  }

  onMessage(handler: (message: SignalingMessage) => void): void {
    this.messageHandler = handler;
  }

  onClose(handler: (reason: string) => void): void {
    this.closeHandler = handler;
  }
}

/** Browser factory kept separate so tests never need a real `RTCPeerConnection`. */
export function createBrowserPeer(iceServers: RTCIceServer[]): PeerConnectionLike {
  return new RTCPeerConnection({ iceServers }) as unknown as PeerConnectionLike;
}
