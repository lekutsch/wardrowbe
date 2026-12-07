'use client';

import { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import {
  ArrowLeft,
  Check,
  ImagePlus,
  Loader2,
  MessageCircle,
  Replace,
  RotateCcw,
  Send,
} from 'lucide-react';
import { useFormatter, useTranslations } from 'next-intl';
import { useQueryClient } from '@tanstack/react-query';

import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { TryOnPieces } from '@/components/tryon/try-on-pieces';
import { useDescribeError } from '@/lib/errors';
import {
  ASK_EXAMPLES,
  askAssistant,
  createInspo,
  type AskExample,
  type ChatTurn,
  type InspoPlan,
  type OutfitChoice,
  useInspoConfig,
  useInspoOutfits,
} from '@/lib/hooks/use-assistant';
import { useOccasionLabel } from '@/lib/hooks/use-translated-constants';
import { queryKeys } from '@/lib/hooks/query-keys';
import { keptWith, splitTryable, type TryOnPiece } from '@/lib/tryon-pieces';
import { cn, parseDateString } from '@/lib/utils';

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
  /** The AI's own plan, kept so the user can go back to it after choosing another outfit. */
  suggested?: InspoPlan | null;
  picture?: InspoState;
}

/** The plan with another owned outfit as the base: its pieces, minus the ones the new pieces
 * replace (the server applies the same rule). */
function onOutfit(plan: InspoPlan, outfit: OutfitChoice): InspoPlan {
  return {
    ...plan,
    base_outfit_id: outfit.id,
    base_outfit_name: outfit.name,
    keep_items: keptWith(
      outfit.items,
      plan.new_pieces.map((p) => p.type)
    ),
  };
}

function piecesOf(plan: InspoPlan): TryOnPiece[] {
  return [
    ...keptWith(
      plan.keep_items,
      plan.new_pieces.map((p) => p.type)
    ).map((i) => ({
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
  return (
    <Suspense fallback={null}>
      <AskAi />
    </Suspense>
  );
}

function AskAi() {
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
          suggested: reply.inspo,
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

  // A question picked on the dashboard card (?ask=color) is asked once, then the address is
  // cleaned so a reload doesn't ask again.
  const searchParams = useSearchParams();
  const router = useRouter();
  const askedFromLink = useRef(false);
  useEffect(() => {
    const key = searchParams.get('ask') as AskExample | null;
    if (askedFromLink.current || !key || !ASK_EXAMPLES.includes(key)) return;
    // Deferred, so React's dev double mount (which aborts the first mount's requests) can't
    // swallow the question.
    const timer = setTimeout(() => {
      askedFromLink.current = true;
      router.replace('/dashboard/ask');
      void send(t(`examples.${key}`), []);
    }, 0);
    return () => clearTimeout(timer);
  }, [router, searchParams, send, t]);

  const setPlan = useCallback((id: number, plan: InspoPlan) => {
    setMessages((all) =>
      all.map((m) =>
        m.id === id && m.picture
          ? { ...m, inspo: plan, picture: { ...m.picture, status: 'idle', image: undefined } }
          : m
      )
    );
  }, []);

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
          {ASK_EXAMPLES.map((key) => (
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
                  suggested={m.suggested ?? null}
                  onPlanChange={(plan) => setPlan(m.id, plan)}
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
  suggested,
  onPlanChange,
  state,
  hasPhoto,
  used,
  limit,
  onIncludeExtras,
  onCreate,
}: {
  plan: InspoPlan;
  suggested: InspoPlan | null;
  onPlanChange: (plan: InspoPlan) => void;
  state: InspoState;
  hasPhoto: boolean;
  used: number;
  limit: number;
  onIncludeExtras: (next: boolean) => void;
  onCreate: () => void;
}) {
  const t = useTranslations('assistant');
  const [choosing, setChoosing] = useState(false);
  const pieces = piecesOf(plan);
  const ownChoice = suggested && plan.base_outfit_id !== suggested.base_outfit_id;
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
          <li className="break-words" data-testid="inspo-base">
            {plan.base_outfit_name
              ? t('inspo.baseOutfit', { name: plan.base_outfit_name })
              : plan.base_outfit_id
                ? t('inspo.baseOutfitUnnamed')
                : t('inspo.baseOwnPieces')}
          </li>
        </ul>
        {state.status !== 'running' && (
          <div className="flex flex-wrap gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setChoosing(true)}
              data-testid="inspo-choose-outfit"
            >
              <Replace className="mr-1 h-4 w-4" />
              {t('inspo.chooseOutfit')}
            </Button>
            {ownChoice && suggested && (
              <Button variant="ghost" size="sm" onClick={() => onPlanChange(suggested)}>
                <RotateCcw className="mr-1 h-4 w-4" />
                {t('inspo.backToSuggestion')}
              </Button>
            )}
          </div>
        )}
        <OutfitPicker
          open={choosing}
          onOpenChange={setChoosing}
          current={plan.base_outfit_id}
          onPick={(outfit) => {
            onPlanChange(onOutfit(plan, outfit));
            setChoosing(false);
          }}
        />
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

function OutfitPicker({
  open,
  onOpenChange,
  current,
  onPick,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  current: string | null;
  onPick: (outfit: OutfitChoice) => void;
}) {
  const t = useTranslations('assistant');
  const occasionLabel = useOccasionLabel();
  const format = useFormatter();
  const dayLabel = (day: string | null) =>
    day ? format.dateTime(parseDateString(day), { weekday: 'short', day: 'numeric', month: 'short' }) : '';
  const { data: outfits, isLoading, isError } = useInspoOutfits(open);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-dialog overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t('picker.title')}</DialogTitle>
          <DialogDescription>{t('picker.description')}</DialogDescription>
        </DialogHeader>
        {isLoading && <Loader2 className="mx-auto h-5 w-5 animate-spin text-muted-foreground" />}
        {isError && <p className="text-sm text-destructive">{t('error')}</p>}
        {outfits && outfits.length === 0 && (
          <p className="text-sm text-muted-foreground">{t('picker.empty')}</p>
        )}
        <div className="space-y-2" data-testid="inspo-outfit-list">
          {outfits?.map((outfit) => (
            <button
              key={outfit.id}
              type="button"
              onClick={() => onPick(outfit)}
              className={cn(
                'w-full space-y-2 rounded-lg border p-2 text-left hover:bg-accent',
                outfit.id === current && 'border-primary'
              )}
            >
              <span className="flex items-start justify-between gap-2 text-sm">
                <span className="min-w-0 break-words font-medium">
                  {outfit.name ?? occasionLabel(outfit.occasion)}
                </span>
                {outfit.id === current && <Check className="h-4 w-4 shrink-0 text-primary" />}
              </span>
              <span className="block text-xs text-muted-foreground">
                {outfit.kind === 'lookbook'
                  ? t('picker.lookbook')
                  : t(`picker.${outfit.kind}`, { day: dayLabel(outfit.day) })}
              </span>
              <span className="flex flex-wrap gap-1">
                {outfit.items.slice(0, 8).map((item) => (
                  <span
                    key={item.id}
                    className="h-12 w-12 overflow-hidden rounded-md border bg-muted"
                  >
                    {item.thumbnail_url && (
                      // eslint-disable-next-line @next/next/no-img-element -- signed private URL
                      <img
                        src={item.thumbnail_url}
                        alt={item.name ?? item.type}
                        className="h-full w-full object-cover"
                      />
                    )}
                  </span>
                ))}
              </span>
            </button>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}
