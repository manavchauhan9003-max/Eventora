import { Link } from 'react-router-dom';
import { Compass } from 'lucide-react';
import { Button } from '@/components/ui/Button';

export function NotFoundPage() {
  return (
    <div className="ambient-lavender flex min-h-[70vh] flex-col items-center justify-center px-6 py-12 text-center">
      <div className="bento-card flex max-w-md flex-col items-center p-8 sm:p-10">
        <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[#F1ECFF] text-[#6D4AFF]">
          <Compass className="h-7 w-7" />
        </div>
        <h1 className="mt-5 font-display text-2xl font-extrabold tracking-tight text-[#161224] sm:text-3xl">
          Page not found
        </h1>
        <p className="mt-2 text-sm text-[#5B546D]">
          The page you&apos;re looking for doesn&apos;t exist or may have been moved.
        </p>
        <Link to="/events" className="mt-6">
          <Button>Explore Events</Button>
        </Link>
      </div>
    </div>
  );
}
