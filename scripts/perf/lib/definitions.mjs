// VELOCITY definitions: targets, routes and resource budgets come only from the
// mission files. Nothing in scripts/perf may restate a budget value.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parse } from 'yaml';

export const repoRoot = fileURLToPath(new URL('../../..', import.meta.url)).replace(/\/$/, '');
export const velocityDir = join(repoRoot, 'docs/performance/velocity');

export function loadDefinitions(dir = velocityDir) {
  const acceptance = parse(readFileSync(join(dir, 'acceptance-criteria.yaml'), 'utf8'));
  const routesFile = acceptance.routes_file ?? 'route-budgets.yaml';
  const routeBudgets = parse(readFileSync(join(dir, routesFile), 'utf8'));
  if (!Array.isArray(routeBudgets?.routes) || routeBudgets.routes.length === 0) {
    throw new Error(`${routesFile} has no routes`);
  }
  if (!acceptance.resource_budgets) throw new Error('acceptance-criteria.yaml has no resource_budgets');
  return { acceptance, routes: routeBudgets.routes, resourceBudgets: acceptance.resource_budgets };
}

/**
 * Join each route in route-budgets.yaml with the concrete paths a harness config
 * gives for it. A route without an instance is an error: routes cannot be
 * skipped by leaving them out of a config.
 */
export function routeInstances(routes, configured) {
  const byRoute = new Map();
  for (const route of routes) {
    const instances = configured[route.route];
    if (!Array.isArray(instances) || instances.length === 0) {
      throw new Error(`No instance configured for route ${route.route}; every route in route-budgets.yaml must be measured`);
    }
    byRoute.set(route.route, instances.map(instance => ({ ...instance, route })));
  }
  const unknown = Object.keys(configured).filter(key => !routes.some(route => route.route === key));
  if (unknown.length) throw new Error(`Config names routes that route-budgets.yaml does not: ${unknown.join(', ')}`);
  return [...byRoute.values()].flat();
}
