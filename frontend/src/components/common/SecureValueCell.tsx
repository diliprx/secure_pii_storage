import React, { useState, useEffect } from 'react';
import { Eye, EyeOff, Lock, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';

// Fixed-width mask so the masked display never leaks the real value's length
const MASK = '••••••••';

interface SecureValueCellProps {
  revealDuration?: number;
  /** Fetches the decrypted value. It is held only in this cell's state while revealed. */
  onReveal: () => Promise<string | null>;
}

export const SecureValueCell: React.FC<SecureValueCellProps> = ({
  revealDuration = 5,
  onReveal,
}) => {
  const [revealedValue, setRevealedValue] = useState<string | null>(null);
  const [countdown, setCountdown] = useState(0);
  const [isFetching, setIsFetching] = useState(false);

  const isRevealed = revealedValue !== null;

  useEffect(() => {
    if (!isRevealed) return;
    if (countdown <= 0) {
      // Drop the plaintext from memory as soon as the window closes
      setRevealedValue(null);
      return;
    }
    const timer = setTimeout(() => setCountdown(c => c - 1), 1000);
    return () => clearTimeout(timer);
  }, [isRevealed, countdown]);

  const handleReveal = async () => {
    setIsFetching(true);
    try {
      const value = await onReveal();
      if (value !== null) {
        setRevealedValue(value);
        setCountdown(revealDuration);
      }
    } finally {
      setIsFetching(false);
    }
  };

  const handleHide = () => {
    setRevealedValue(null);
    setCountdown(0);
  };

  return (
    <div className="flex items-center gap-2">
      <div className="flex items-center gap-2 min-w-[120px]">
        {!isRevealed && (
          <Lock className="w-3.5 h-3.5 text-secure flex-shrink-0" />
        )}
        <span
          className={cn(
            "font-mono text-sm transition-all duration-300",
            isRevealed ? "text-foreground" : "text-muted-foreground select-none"
          )}
        >
          {isRevealed ? revealedValue : MASK}
        </span>
      </div>

      <div className="flex items-center gap-1">
        {isRevealed ? (
          <>
            <span className="text-xs text-muted-foreground tabular-nums">
              {countdown}s
            </span>
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              onClick={handleHide}
              aria-label="Hide value"
            >
              <EyeOff className="w-4 h-4" />
            </Button>
          </>
        ) : (
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7 text-muted-foreground hover:text-foreground"
            onClick={handleReveal}
            disabled={isFetching}
            aria-label="Reveal value"
          >
            {isFetching ? <Loader2 className="w-4 h-4 animate-spin" /> : <Eye className="w-4 h-4" />}
          </Button>
        )}
      </div>
    </div>
  );
};
