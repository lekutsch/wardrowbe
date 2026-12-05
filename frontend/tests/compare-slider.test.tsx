import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { CompareSlider } from '@/components/tryon/compare-slider';

function renderSlider() {
  render(
    <CompareSlider
      beforeSrc="/before.jpg"
      afterSrc="/after.jpg"
      beforeLabel="Original"
      afterLabel="Try-On Result"
      sliderLabel="Compare"
    />
  );
  return {
    before: screen.getByAltText('Original') as HTMLImageElement,
    slider: screen.getByLabelText('Compare') as HTMLInputElement,
    container: screen.getByTestId('compare-slider'),
  };
}

describe('CompareSlider', () => {
  it('starts in the middle with both labels shown', () => {
    const { before, slider } = renderSlider();
    expect(slider.value).toBe('50');
    expect(before.style.clipPath).toBe('inset(0 50% 0 0)');
    expect(screen.getAllByText('Original').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Try-On Result').length).toBeGreaterThan(0);
  });

  it('reveals more of the original as the slider moves right', () => {
    const { before, slider } = renderSlider();
    fireEvent.change(slider, { target: { value: '80' } });
    expect(before.style.clipPath).toBe('inset(0 20% 0 0)');
  });

  it('follows a drag across the image and clamps at the edges', () => {
    const { before, container } = renderSlider();
    container.getBoundingClientRect = () =>
      ({ left: 100, width: 200, top: 0, height: 300, right: 300, bottom: 300, x: 100, y: 0, toJSON: () => ({}) }) as DOMRect;
    fireEvent.pointerDown(container, { clientX: 150, pointerId: 1 });
    expect(before.style.clipPath).toBe('inset(0 75% 0 0)');
    fireEvent.pointerMove(container, { clientX: 1000, pointerId: 1 });
    expect(before.style.clipPath).toBe('inset(0 0% 0 0)');
    fireEvent.pointerUp(container, { pointerId: 1 });
    fireEvent.pointerMove(container, { clientX: 100, pointerId: 1 });
    expect(before.style.clipPath).toBe('inset(0 0% 0 0)');
  });

  it('lets a finger scroll past the photo: touch only moves the slider on a drag or tap', () => {
    const { before, container } = renderSlider();
    container.getBoundingClientRect = () =>
      ({ left: 100, width: 200, top: 0, height: 300, right: 300, bottom: 300, x: 100, y: 0, toJSON: () => ({}) }) as DOMRect;
    expect(container.className).toContain('touch-pan-y');
    fireEvent.pointerDown(container, { clientX: 150, pointerId: 2, pointerType: 'touch' });
    expect(before.style.clipPath).toBe('inset(0 50% 0 0)');
    // The browser cancels the pointer when the swipe becomes a scroll.
    fireEvent.pointerCancel(container, { pointerId: 2, pointerType: 'touch' });
    fireEvent.pointerUp(container, { clientX: 150, pointerId: 2, pointerType: 'touch' });
    expect(before.style.clipPath).toBe('inset(0 50% 0 0)');
    // A tap sets the position.
    fireEvent.pointerDown(container, { clientX: 250, pointerId: 3, pointerType: 'touch' });
    fireEvent.pointerUp(container, { clientX: 250, pointerId: 3, pointerType: 'touch' });
    expect(before.style.clipPath).toBe('inset(0 25% 0 0)');
  });
});
