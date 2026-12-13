import { lazy } from 'react';
import type { ComponentProps, ComponentType } from 'react';

type AnyComponent = ComponentType<any>;

export type RouteScreen<C extends AnyComponent> = ComponentType<ComponentProps<C>> & {
  /** Loads the screen's chunk; once it resolves the screen renders without suspending. */
  preload(): Promise<C>;
};

/**
 * A route screen in its own chunk that renders synchronously once preloaded.
 *
 * `React.lazy` suspends on the first render even when the chunk is already in
 * the module map, which would commit the loading placeholder before the page.
 * The client awaits `preload()` (the chunk is modulepreloaded in the document
 * head) before its first render, so the screen paints in that first commit.
 * An unloaded screen still falls back to `lazy`, so a caller that skips the
 * preload gets a Suspense fallback rather than an error.
 */
export function routeScreen<C extends AnyComponent>(load: () => Promise<C>): RouteScreen<C> {
  let loaded: C | undefined;
  let pending: Promise<C> | undefined;
  const preload = () => pending ??= load().then(component => (loaded = component));
  const Lazy = lazy(() => preload().then(component => ({ default: component })));
  function Screen(props: ComponentProps<C>) {
    const Component: AnyComponent = loaded ?? Lazy;
    return <Component {...props} />;
  }
  return Object.assign(Screen, { preload });
}
