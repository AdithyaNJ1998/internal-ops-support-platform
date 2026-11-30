import { Component } from 'react';
import type { ErrorInfo, ReactNode } from 'react';

// Last line of defence: a screen that throws shows a friendly page instead of a blank one.
export default class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Screen crashed', error, info.componentStack);
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <main className="center-page">
        <section className="notice-card" role="alert">
          <div className="notice-icon" aria-hidden="true">!</div>
          <h1>Something went wrong</h1>
          <p className="muted">This screen could not load.</p>
          <button type="button" className="btn btn-primary" onClick={() => window.location.reload()}>
            Try again
          </button>
        </section>
      </main>
    );
  }
}
