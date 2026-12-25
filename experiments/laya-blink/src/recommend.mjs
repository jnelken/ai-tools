/** The pre-registered go / no-go / revisit rule from config.mjs. */
import {
  GO_MARGIN,
  GO_MAX_MEDIAN_MS,
  REVISIT_DEFICIT,
  REVISIT_RESCUES,
} from './config.mjs';

export function recommend({ grep, blink, rescues }) {
  if (blink.fallbacks > 0) return 'invalid-run';
  if (
    blink.hits >= grep.hits + GO_MARGIN &&
    blink.tokens <= grep.tokens &&
    blink.medianMs <= GO_MAX_MEDIAN_MS
  ) {
    return 'go';
  }
  if (blink.hits >= grep.hits - REVISIT_DEFICIT || rescues >= REVISIT_RESCUES) return 'revisit';
  return 'no-go';
}
