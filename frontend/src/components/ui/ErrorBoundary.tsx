import { Component, type ErrorInfo, type ReactNode } from 'react';
import { AlertTriangle } from 'lucide-react';
import { Button } from './Button';

interface State {
  hasError: boolean;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Unhandled UI error:', error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="ambient-lavender flex min-h-dvh flex-col items-center justify-center p-6 text-center">
          <div className="bento-card flex max-w-sm flex-col items-center p-8">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[#FFF1F3] text-[#C93654]">
              <AlertTriangle className="h-7 w-7" />
            </div>
            <h1 className="mt-4 font-display text-xl font-bold text-[#161224]">
              Something went wrong
            </h1>
            <p className="mt-1.5 text-sm text-[#5B546D]">
              An unexpected error occurred in the interface. Try reloading the page.
            </p>
            <Button className="mt-5" onClick={() => window.location.reload()}>
              Reload Page
            </Button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
