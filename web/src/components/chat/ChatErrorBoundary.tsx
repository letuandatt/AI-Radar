import { Component, type ReactNode } from 'react';

export class ChatErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }

  render() {
    if (this.state.failed) {
      return <p role="alert" className="chat-notice">Couldn’t display this conversation. Start a new chat to continue.</p>;
    }
    return this.props.children;
  }
}
