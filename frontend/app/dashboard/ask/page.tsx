'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, ImagePlus, Loader2, MessageCircle, RotateCcw, Send } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { useQueryClient } from '@tanstack/react-query';

import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';
import { TryOnPieces } from '@/components/tryon/try-on-pieces';
import { useDescribeError } from '@/lib/errors';
import {
  askAssistant,
  createInspo,
  type ChatTurn,
  type InspoPlan,
  useInspoConfig,
} from '@/lib/hooks/use-assistant';
import { queryKeys } from '@/lib/hooks/query-keys';
import { splitTryable, type TryOnPiece } from '@/lib/tryon-pieces';
import { cn } from '@/lib/utils';

interface InspoState {
  includeExtras: boolean;
  status: 'idle' | 'running' | 'done' | 'failed';
  image?: string;
  error?: string;
}

interface Message {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  inspo?: InspoPlan | null;
  picture?: InspoState;
}

const EXAMPLES = ['color', 'wearMore', 'nextBuy'] as const;

function piecesOf(plan: InspoPlan): TryOnPiece[] {
  return [
    ...plan.keep_items.map((i) => ({
      id: i.id,
      type: i.type,
      name: i.name,
      thumbnail_url: i.thumbnail_url,
    })),
    ...plan.new_pieces.map((p, n) => ({
      id: `new-${n}`,
      type: p.type,
      name: p.description,
      thumbnail_url: null,
      isNew: true,
    })),
  ];
}

function history(messages: Message[]): ChatTurn[] {
  return messages.map((m) => ({
    role: m.role,
    content: m.content,
    inspo: m.inspo
      ? {
          title: m.inspo.title,
          keep_item_ids: m.inspo.keep_items.map((i) => i.id),
          new_pieces: m.inspo.new_pieces,
        }
      : null,
  }));
}

/**
 * Ask AI (Michael, 2026-12-07): a small chat with the stylist AI, which knows the wardrobe,
 * outfits, days, preferences and what it learned. It can offer an inspo picture: the try-on
 * photo in an owned outfit with a new piece swapped in. Nothing here is saved anywhere: the chat
 * and the pictures are gone when the page is left.
 */
export default function AskAiPage() {
  const t = useTranslations('assistant');
  const describeError = useDescribeError();
  const { data: inspoConfig } = useInspoConfig();
  const queryClient = useQueryClient();
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState('');
  const [thinking, setThinking] = useState(false);
  const [error, setError] = useState<{ text: string; question: string } | null>(null);
  const nextId = useRef(1);
  const abort = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    abort.current = new AbortController();
    return () => abort.current?.abort();
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, thinking, error]);

  const updatePicture = useCallback((id: number, change: Partial<InspoState>) => {
    setMessages((all) =>
      all.map((m) =>
        m.id === id && m.picture ? { ...m, picture: { ...m.picture, ...change } } : m
      )
    );
  }, []);

  const makePicture = useCallback(
    async (message: Message, includeExtras: boolean) => {
      if (!message.inspo) return;
      updatePicture(message.id, { status: 'running', error: undefined, image: undefined });
      try {
        const result = await createInspo(message.inspo, includeExtras, abort.current?.signal);
        updatePicture(message.id, { status: 'done', image: result.image });
      } catch (e) {
        if (abort.current?.signal.aborted) return;
        updatePicture(message.id, { status: 'failed', error: describeError(e, t('error')) });
      } finally {
        void queryClient.invalidateQueries({ queryKey: queryKeys.inspoConfig });
      }
    },
    [describeError, queryClient, t, updatePicture]
  );

  const send = useCallback(
    async (question: string, earlier: Message[]) => {
      const text = question.trim();
      if (!text || thinking) return;
      setError(null);
      setDraft('');
      const asked: Message = { id: nextId.current++, role: 'user', content: text };
      setMessages([...earlier, asked]);
      setThinking(true);
      try {
        const reply = await askAssistant(text, history(earlier), abort.current?.signal);
        const answer: Message = {
          id: nextId.current++,
          role: 'assistant',
          content: reply.answer,
          inspo: reply.inspo,
          picture: reply.inspo ? { includeExtras: false, status: 'idle' } : undefined,
        };
        setMessages([...earlier, asked, answer]);
        if (reply.make_inspo_now && reply.inspo && inspoConfig?.has_photo) {
          void makePicture(answer, false);
        }
      } catch (e) {
        if (abort.current?.signal.aborted) return;
        // The question goes back into the box, so it can be sent again as it was.
        setMessages(earlier);
        setDraft(text);
        setError({ text: describeError(e, t('error')), question: text });
      } finally {
        setThinking(false);
      }
    },
    [describeError, inspoConfig?.has_photo, makePicture, t, thinking]
  );

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    void send(draft, messages);
  };

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-col gap-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <Link
            href="/dashboard"
            className="mb-1 inline-flex items-center text-sm text-muted-foreground hover:text-foreground"
          >
            <ArrowLeft className="mr-1 h-4 w-4" />
            {t('back')}
          </Link>
          <h1 className="flex items-center gap-2 text-2xl font-bold tracking-tight">
            <MessageCircle className="h-6 w-6 shrink-0" />
            {t('title')}
          </h1>
          <p className="text-sm text-muted-foreground">{t('subtitle')}</p>
        </div>
        {messages.length > 0 && (
          <Button
            variant="outline"
            size="sm"
            className="shrink-0"
            disabled={thinking}
            onClick={() => {
              setMessages([]);
              setError(null);
              setDraft('');
            }}
          >
            <RotateCcw className="mr-1 h-4 w-4" />
            {t('newChat')}
          </Button>
        )}
      </div>

      {messages.length === 0 && !thinking && (
        <div className="space-y-2" data-testid="ask-examples">
          <p className="text-sm font-medium">{t('examples.title')}</p>
          {EXAMPLES.map((key) => (
            <button
              key={key}
              type="button"
              onClick={() => void send(t(`examples.${key}`), [])}
              className="block w-full rounded-lg border bg-card px-3 py-2 text-left text-sm hover:bg-accent"
            >
              {t(`examples.${key}`)}
            </button>
          ))}
        </div>
      )}

      <div className="space-y-3" data-testid="ask-messages">
        {messages.map((m) => (
          <div
            key={m.id}
            className={cn('flex', m.role === 'user' ? 'justify-end' : 'justify-start')}
          >
            <div
              className={cn(
                'min-w-0 max-w-[85%] space-y-3 rounded-2xl px-4 py-2 text-sm',
                m.role === 'user'
                  ? 'bg-primary text-primary-foreground'
                  : 'w-full bg-muted text-foreground'
              )}
            >
              <p className="whitespace-pre-wrap break-words">{m.content}</p>
              {m.inspo && m.picture && inspoConfig?.enabled && (
                <InspoCard
                  plan={m.inspo}
                  state={m.picture}
                  hasPhoto={!!inspoConfig.has_photo}
                  used={inspoConfig.used_today}
                  limit={inspoConfig.daily_limit}
                  onIncludeExtras={(next) => updatePicture(m.id, { includeExtras: next })}
                  onCreate={() => void makePicture(m, m.picture?.includeExtras ?? false)}
                />
              )}
            </div>
          </div>
        ))}
        {thinking && (
          <div className="flex justify-start">
            <div className="flex items-center gap-2 rounded-2xl bg-muted px-4 py-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              {t('thinking')}
            </div>
          </div>
        )}
        {error && (
          <p className="text-sm text-destructive" role="alert">
            {error.text}
          </p>
        )}
        <div ref={endRef} />
      </div>

      <form
        onSubmit={submit}
        className="sticky bottom-mobile-nav z-10 -mx-1 flex items-end gap-2 rounded-xl border bg-background p-2 shadow-sm lg:bottom-4"
      >
        <Textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder={t('placeholder')}
          maxLength={2000}
          rows={1}
          className="max-h-40 min-h-[44px] flex-1 resize-none border-0 text-base focus-visible:ring-0 focus-visible:ring-offset-0 sm:text-sm"
          aria-label={t('placeholder')}
        />
        <Button
          type="submit"
          size="icon"
          className="h-11 w-11 shrink-0"
          disabled={thinking || !draft.trim()}
          aria-label={t('send')}
        >
          {thinking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
        </Button>
      </form>
    </div>
  );
}

function InspoCard({
  plan,
  state,
  hasPhoto,
  used,
  limit,
  onIncludeExtras,
  onCreate,
}: {
  plan: InspoPlan;
  state: InspoState;
  hasPhoto: boolean;
  used: number;
  limit: number;
  onIncludeExtras: (next: boolean) => void;
  onCreate: () => void;
}) {
  const t = useTranslations('assistant');
  const pieces = piecesOf(plan);
  const newDressed = splitTryable(
    pieces.filter((p) => p.isNew),
    state.includeExtras
  ).wearable.length;
  const title = plan.title ?? t('inspo.title');

  return (
    <Card className="overflow-hidden" data-testid="inspo-card">
      <CardContent className="space-y-3 p-3">
        <p className="flex items-center gap-2 font-medium">
          <ImagePlus className="h-4 w-4 shrink-0" />
          <span className="min-w-0 break-words">{title}</span>
        </p>
        <ul className="space-y-0.5 text-xs text-muted-foreground">
          {plan.new_pieces.map((p, n) => (
            <li key={n} className="break-words">
              {t('inspo.newPiece', { description: p.description })}
            </li>
          ))}
        </ul>
        {state.status === 'done' && state.image ? (
          <div className="space-y-2">
            {/* eslint-disable-next-line @next/next/no-img-element -- in-memory data URL */}
            <img
              src={state.image}
              alt={t('inspo.alt', { title })}
              className="w-full rounded-md"
              data-testid="inspo-image"
            />
            <p className="text-xs text-muted-foreground">{t('inspo.notSaved')}</p>
            <Button variant="outline" size="sm" onClick={onCreate}>
              <RotateCcw className="mr-1 h-4 w-4" />
              {t('inspo.again')}
            </Button>
          </div>
        ) : !hasPhoto ? (
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground">{t('inspo.needsPhoto')}</p>
            <Button asChild variant="outline" size="sm">
              <Link href="/dashboard/try-on">{t('inspo.addPhoto')}</Link>
            </Button>
          </div>
        ) : (
          <>
            <TryOnPieces
              pieces={pieces}
              includeExtras={state.includeExtras}
              onIncludeExtrasChange={onIncludeExtras}
            />
            {state.status === 'running' ? (
              <p className="flex items-center gap-2 text-xs text-muted-foreground">
                <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
                {t('inspo.creating')}
              </p>
            ) : (
              <div className="space-y-1">
                <Button
                  size="sm"
                  className="w-full sm:w-auto"
                  onClick={onCreate}
                  disabled={newDressed === 0 || used >= limit}
                  data-testid="inspo-create"
                >
                  <ImagePlus className="mr-1 h-4 w-4" />
                  {t('inspo.create')}
                </Button>
                <p className="text-xs text-muted-foreground">
                  {t('inspo.used', { used, limit })}
                </p>
              </div>
            )}
            {state.status === 'failed' && state.error && (
              <p className="text-xs text-destructive" role="alert">
                {state.error}
              </p>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
