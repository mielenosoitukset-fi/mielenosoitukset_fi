// VELOCITY definitions: targets, routes and resource budgets come only from the
// mission files. Nothing in scripts/perf may restate a budget value.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { isScalar, parseDocument, visit } from 'yaml';

export const repoRoot = fileURLToPath(new URL('../../..', import.meta.url)).replace(/\/$/, '');
export const velocityDir = join(repoRoot, 'docs/performance/velocity');

// definitions_guard.py reads these files with PyYAML (YAML 1.1) and this loader
// with `yaml` (YAML 1.2). The two read some plain scalars differently: 0144 is
// 100 or 144, 1_00 and 5:00 are numbers or strings, yes is a boolean or a
// string, << merges a mapping or is a key. Both refuse every such form, so they
// never read different targets: a plain scalar that either version reads as a
// non-string must be a plain decimal, true, false or a null, and anchors,
// aliases, tags, directives and duplicate keys are refused.
const DECIMAL = /^(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$/;
const AGREED = new Set(['true', 'false', '', '~', 'null', 'Null', 'NULL']);
// PyYAML's YAML 1.1 implicit resolvers: plain scalars it reads as a non-string.
const YAML11_NON_STRING = [
  /^(?:yes|Yes|YES|no|No|NO|true|True|TRUE|false|False|FALSE|on|On|ON|off|Off|OFF)$/,
  /^(?:[-+]?(?:[0-9][0-9_]*)\.[0-9_]*(?:[eE][-+][0-9]+)?|\.[0-9_]+(?:[eE][-+][0-9]+)?|[-+]?[0-9][0-9_]*(?::[0-5]?[0-9])+\.[0-9_]*|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$/,
  /^(?:[-+]?0b[0-1_]+|[-+]?0[0-7_]+|[-+]?(?:0|[1-9][0-9_]*)|[-+]?0x[0-9a-fA-F_]+|[-+]?[1-9][0-9_]*(?::[0-5]?[0-9])+)$/,
  /^(?:<<)$/,
  /^(?:~|null|Null|NULL|)$/,
  /^(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}(?:[Tt]|[ \t]+)[0-9]{1,2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]*)?(?:[ \t]*(?:Z|[-+][0-9]{1,2}(?::[0-9]{2})?))?)$/,
  /^(?:=)$/,
];

/** Parse a definition file, refusing every form the guard could read differently. */
export function parseDefinitions(text, name) {
  const doc = parseDocument(text, { version: '1.2', merge: false, uniqueKeys: true });
  const problems = [...doc.errors, ...doc.warnings].map(error => error.message);
  if (doc.directives?.yaml?.explicit) problems.push('a %YAML directive');
  visit(doc, {
    Alias(_, node) { problems.push(`an alias (*${node.source})`); },
    Node(_, node) {
      if (node.anchor) problems.push(`an anchor (&${node.anchor})`);
      if (node.tag) problems.push(`a tag (${node.tag})`);
      if (!isScalar(node) || node.type !== 'PLAIN') return;
      const source = node.source ?? String(node.value);
      if (source === '<<') problems.push('a merge key (<<)');
      else if ((typeof node.value !== 'string' || YAML11_NON_STRING.some(pattern => pattern.test(source)))
        && !(DECIMAL.test(source) || AGREED.has(source))) {
        problems.push(`${JSON.stringify(source)} reads differently in YAML 1.1 and 1.2`);
      }
    },
  });
  if (problems.length) throw new Error(`${name}: refused: ${problems.join('; ')}`);
  return doc.toJS();
}

/** Every leaf under a target must be a finite number. */
function requireNumbers(value, label) {
  if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
    for (const [key, child] of Object.entries(value)) requireNumbers(child, `${label}.${key}`);
  } else if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new Error(`${label} is ${JSON.stringify(value)}, not a finite number`);
  }
}

export function loadDefinitions(dir = velocityDir) {
  const acceptance = parseDefinitions(readFileSync(join(dir, 'acceptance-criteria.yaml'), 'utf8'), 'acceptance-criteria.yaml');
  const routesFile = acceptance.routes_file ?? 'route-budgets.yaml';
  const routeBudgets = parseDefinitions(readFileSync(join(dir, routesFile), 'utf8'), routesFile);
  if (!Array.isArray(routeBudgets?.routes) || routeBudgets.routes.length === 0) {
    throw new Error(`${routesFile} has no routes`);
  }
  if (!acceptance.resource_budgets) throw new Error('acceptance-criteria.yaml has no resource_budgets');
  requireNumbers(acceptance.resource_budgets, 'resource_budgets');
  if (acceptance.site_wide) requireNumbers(acceptance.site_wide, 'site_wide');
  for (const route of routeBudgets.routes) {
    for (const metric of ['TTFB', 'LCP', 'INP', 'CLS']) {
      if (metric in route) requireNumbers(route[metric], `${route.route} ${metric}`);
    }
  }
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
