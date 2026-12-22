import { readFile } from 'node:fs/promises';
import { homedir } from 'node:os';
import path from 'node:path';
import { Tokenizer } from '@huggingface/tokenizers';
import {
  LAYA_MODEL_REPO,
  LAYA_MODEL_REVISION,
  STATE_TOKEN_BUDGET,
} from './constants.mjs';
import { difficultyQuestions } from './questions.mjs';

const HEAD_MAX_LEN = 192;

/** Python's json.dumps(obj, ensure_ascii=False), matching Laya.serializeState. */
export function pyJsonDumps(value) {
  if (value === null || value === undefined) return 'null';
  if (typeof value === 'string') return JSON.stringify(value);
  if (typeof value === 'number') {
    return Number.isInteger(value) ? String(value) : JSON.stringify(value);
  }
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (Array.isArray(value)) return `[${value.map(pyJsonDumps).join(', ')}]`;
  return `{${Object.entries(value)
    .map(([key, item]) => `${JSON.stringify(key)}: ${pyJsonDumps(item)}`)
    .join(', ')}}`;
}

export function serializeState(state) {
  return typeof state === 'string' ? state : pyJsonDumps(state);
}

function toInternal(question) {
  let criteria = question.criteria;
  if (question.type === 'choice' && Array.isArray(criteria)) {
    criteria = Object.fromEntries(criteria.map((label) => [label, null]));
  }
  return {
    t: question.type,
    ins:
      typeof question.instructions === 'string'
        ? question.instructions
        : pyJsonDumps(question.instructions),
    crit: criteria,
  };
}

function renderOptions(question) {
  if (question.t === 'choice') {
    return Object.entries(question.crit).map(([key, value]) =>
      value ? `${key}: ${value}` : key,
    );
  }
  if (question.t === 'score') {
    return question.crit.map((label, index) => `level ${index}: ${label}`);
  }
  const criteria = question.crit ?? {};
  return [
    `false: ${criteria.false || 'no, the statement does not hold'}`,
    `true: ${criteria.true || 'yes, the statement holds'}`,
  ];
}

/**
 * Remaining state tokens after Laya's question header, matching
 * `@receptron/laya` `buildSequence`. List states keep the newest end.
 */
export function stateRoom(encode, ids, question, maxLen, headMaxLen) {
  const scrub = (text) => text.split(ids.maskTok).join(' ');
  const internal = toInternal(question);
  const options = renderOptions(internal);
  let headIds = encode(`${internal.t} question: ${scrub(internal.ins)}`);
  let optionIds = options.map((option) => [
    ids.mask,
    ...encode(` ${scrub(option)}`).slice(0, 48),
  ]);
  const total = (parts) => parts.reduce((sum, part) => sum + part.length, 0);
  let optionBudget = headMaxLen - total(optionIds);
  if (optionBudget < 16) {
    const per = Math.max(
      4,
      Math.floor((headMaxLen - 16) / Math.max(1, optionIds.length)),
    );
    optionIds = optionIds.map((part) => part.slice(0, per));
    optionBudget = headMaxLen - total(optionIds);
  }
  headIds = headIds.slice(0, Math.max(8, optionBudget));
  const headerLength = 1 + headIds.length + 1 + total(optionIds) + 1;
  return Math.max(0, maxLen - headerLength - 1);
}

/**
 * True only when the packed state is fully visible to every difficulty
 * question. If the tokenizer cannot run, the prompt cannot be confirmed to
 * fit and this returns false.
 */
export function packedStateFitsWindow({
  encode,
  ids,
  state,
  questions = difficultyQuestions(),
  maxLen = STATE_TOKEN_BUDGET,
  headMaxLen = HEAD_MAX_LEN,
}) {
  const scrub = (text) => text.split(ids.maskTok).join(' ');
  const stateIds = encode(scrub(serializeState(state)));
  for (const question of Object.values(questions)) {
    const room = stateRoom(encode, ids, question, maxLen, headMaxLen);
    if (stateIds.length > room) return false;
  }
  return true;
}

export function defaultLayaCacheDir() {
  return (
    process.env.LAYA_CACHE ??
    path.join(process.env.XDG_CACHE_HOME ?? path.join(homedir(), '.cache'), 'receptron-laya')
  );
}

export function resolveLayaModelDir({
  modelDir = process.env.LAYA_MODEL_DIR,
  cacheDir = defaultLayaCacheDir(),
} = {}) {
  if (modelDir) return modelDir;
  return path.join(
    cacheDir,
    LAYA_MODEL_REPO.replace('/', '--'),
    LAYA_MODEL_REVISION,
  );
}

export async function loadLayaTokenizer(modelDir) {
  const read = async (file) =>
    JSON.parse(await readFile(path.join(modelDir, file), 'utf8'));
  const tokenizer = new Tokenizer(
    await read('tokenizer/tokenizer.json'),
    await read('tokenizer/tokenizer_config.json'),
  );
  const id = (token) => {
    const value = tokenizer.token_to_id(token);
    if (value === undefined) {
      throw new Error(`special token ${token} missing from tokenizer`);
    }
    return value;
  };
  return {
    encode: (text) => tokenizer.encode(text, { add_special_tokens: false }).ids,
    ids: {
      cls: id('[CLS]'),
      sep: id('[SEP]'),
      mask: id('[MASK]'),
      pad: id('[PAD]'),
      maskTok: '[MASK]',
    },
  };
}

export async function packedStateFitsLaya(modelDir, state) {
  if (!modelDir) return false;
  try {
    const { encode, ids } = await loadLayaTokenizer(modelDir);
    return packedStateFitsWindow({ encode, ids, state });
  } catch {
    return false;
  }
}
