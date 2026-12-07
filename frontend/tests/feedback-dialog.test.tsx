import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { FeedbackDialog } from '@/components/feedback-dialog'
import { api } from '@/lib/api'

vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn().mockResolvedValue({}) },
  setAccessToken: vi.fn(),
}))
vi.mock('next/image', () => ({ default: () => null }))

function renderDialog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <FeedbackDialog outfit={{ id: 'o1', items: [], feedback: null }} open onClose={() => {}} />
    </QueryClientProvider>,
  )
}

describe('FeedbackDialog', () => {
  it('rates only: it never asks whether the outfit was worn', () => {
    renderDialog()
    expect(screen.getByText('rateThisOutfit')).toBeInTheDocument()
    expect(screen.queryByText('didYouWear')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /noWoreSomethingElse/ })).not.toBeInTheDocument()
  })

  it('sends the rating and comment, and nothing about wearing', async () => {
    renderDialog()
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Nice' } })
    fireEvent.click(screen.getByRole('button', { name: 'submit' }))
    await waitFor(() => expect(api.post).toHaveBeenCalled())
    expect(api.post).toHaveBeenCalledWith('/outfits/o1/feedback', {
      rating: undefined,
      comment: 'Nice',
    })
  })
})
