import type { AutocompleteOption } from "@/components/AutocompleteInput";
import type { DrugCatalogEntry } from "@/types/prescription";

export type ClassificationStatus = "idle" | "matched" | "unknown" | "manual";

export interface AggregatedDrug {
  drugName: string;
  normalizedName: string;
  normalizedBaseName: string;
  totalCount: number;
  isExternal: boolean;
  specs: DrugCatalogEntry[];
}

export const MAX_DROPDOWN_ITEMS = 12;

export function normalizeSearchText(value: string): string {
  return value.trim().replace(/（/g, "(").replace(/）/g, ")").toLowerCase();
}

export function stripExternalPrefix(normalizedName: string): string {
  return normalizedName.replace(/^\(自备\)\s*/, "");
}

/**
 * Shared Rules A–D auto-classification against the hospital drug catalog:
 * - Rule A: Exact (drug_name, specification) match -> catalog's is_external ("matched")
 * - Rule B: drug_name matches catalog & empty spec with consistent flag -> flag ("matched")
 * - Rule C: Explicit "自备" keyword -> external
 * - Rule D: Any unmatched drug or (drug_name, specification) -> default to external ("unknown")
 */
export function classifyDrugRow(
  rawDrugName: string,
  rawSpecification: string,
  catalogEntries: DrugCatalogEntry[] | undefined
): { is_external: boolean; status: ClassificationStatus } {
  const drugName = rawDrugName.trim();
  const specification = rawSpecification.trim();

  if (!drugName) {
    return { is_external: false, status: "idle" };
  }

  if (!catalogEntries) {
    if (drugName.includes("自备")) {
      return { is_external: true, status: "matched" };
    }
    return { is_external: false, status: "idle" };
  }

  const normDrug = normalizeSearchText(drugName);
  const normSpec = normalizeSearchText(specification);
  const drugMatches = catalogEntries.filter(
    (entry) => normalizeSearchText(entry.drug_name) === normDrug
  );

  // Rule A: Exact (drug_name, specification) match
  if (specification) {
    const exactMatch = drugMatches.find(
      (entry) => normalizeSearchText(entry.specification) === normSpec
    );
    if (exactMatch) {
      return { is_external: exactMatch.is_external, status: "matched" };
    }
    // Rule C / Rule D: Unknown (drug_name, specification) combination -> external
    return { is_external: true, status: "unknown" };
  }

  // Rule B: drug_name matches catalog and specification is empty
  if (drugMatches.length > 0) {
    const firstFlag = drugMatches[0].is_external;
    const allSame = drugMatches.every(
      (entry) => entry.is_external === firstFlag
    );
    if (allSame) {
      return { is_external: firstFlag, status: "matched" };
    }
    return { is_external: true, status: "unknown" };
  }

  // Rule C: Explicit (自备) keyword not in catalog
  if (drugName.includes("自备")) {
    return { is_external: true, status: "unknown" };
  }

  // Rule D: Unknown / unmatched drug -> default to external
  return { is_external: true, status: "unknown" };
}

export function aggregateDrugCatalog(
  entries: DrugCatalogEntry[] | undefined
): {
  aggregatedDrugs: AggregatedDrug[];
  drugsByNormalizedName: Map<string, AggregatedDrug>;
} {
  if (!entries) {
    return { aggregatedDrugs: [], drugsByNormalizedName: new Map() };
  }

  const byName = new Map<string, AggregatedDrug>();
  for (const entry of entries) {
    const existing = byName.get(entry.drug_name);
    if (existing) {
      existing.specs.push(entry);
      existing.totalCount += entry.count;
    } else {
      const normalizedName = normalizeSearchText(entry.drug_name);
      byName.set(entry.drug_name, {
        drugName: entry.drug_name,
        normalizedName,
        normalizedBaseName: stripExternalPrefix(normalizedName),
        totalCount: entry.count,
        isExternal: entry.is_external,
        specs: [entry],
      });
    }
  }

  const list = Array.from(byName.values());
  for (const item of list) {
    item.specs.sort((a, b) => b.count - a.count);
  }
  list.sort((a, b) => b.totalCount - a.totalCount);

  const drugsByNormalizedName = new Map<string, AggregatedDrug>();
  for (const drug of list) {
    drugsByNormalizedName.set(drug.normalizedName, drug);
  }
  return { aggregatedDrugs: list, drugsByNormalizedName };
}

export function buildDrugOptions(
  query: string,
  aggregatedDrugs: AggregatedDrug[]
): AutocompleteOption[] {
  const q = normalizeSearchText(query);
  let matches: AggregatedDrug[];

  if (!q) {
    matches = aggregatedDrugs.slice(0, MAX_DROPDOWN_ITEMS);
  } else {
    matches = aggregatedDrugs
      .filter((drug) => drug.normalizedName.includes(q))
      .sort((a, b) => {
        const aExact = a.normalizedName === q ? 1 : 0;
        const bExact = b.normalizedName === q ? 1 : 0;
        if (aExact !== bExact) return bExact - aExact;

        const aPrefix =
          a.normalizedName.startsWith(q) || a.normalizedBaseName.startsWith(q)
            ? 1
            : 0;
        const bPrefix =
          b.normalizedName.startsWith(q) || b.normalizedBaseName.startsWith(q)
            ? 1
            : 0;
        if (aPrefix !== bPrefix) return bPrefix - aPrefix;

        return b.totalCount - a.totalCount;
      })
      .slice(0, MAX_DROPDOWN_ITEMS);
  }

  return matches.map((drug) => {
    const primarySpec = drug.specs[0]?.specification ?? "";
    const specPreview =
      drug.specs.length > 1
        ? `${primarySpec}（共 ${drug.specs.length} 种规格）`
        : primarySpec;

    return {
      id: drug.drugName,
      value: drug.drugName,
      label: drug.drugName,
      sublabel: specPreview ? `常用规格：${specPreview}` : undefined,
      badge: drug.isExternal
        ? { text: "院外自备", variant: "external" }
        : { text: "院内", variant: "in-house" },
    };
  });
}

export function buildSpecOptions(
  drugName: string,
  specQuery: string,
  drugsByNormalizedName: Map<string, AggregatedDrug>,
  catalogSpecs: string[] = []
): AutocompleteOption[] {
  const normDrug = normalizeSearchText(drugName);
  const matchedDrug = normDrug
    ? drugsByNormalizedName.get(normDrug)
    : undefined;
  const q = normalizeSearchText(specQuery);

  const options: AutocompleteOption[] = [];
  const seenSpecs = new Set<string>();

  if (matchedDrug) {
    const exactSpecSelected = matchedDrug.specs.some(
      (s) => normalizeSearchText(s.specification) === q
    );
    const drugSpecs =
      !q || exactSpecSelected
        ? matchedDrug.specs
        : matchedDrug.specs.filter((s) =>
            normalizeSearchText(s.specification).includes(q)
          );

    for (const specEntry of drugSpecs) {
      if (!specEntry.specification) continue;
      seenSpecs.add(specEntry.specification);
      options.push({
        id: `rec-${specEntry.specification}`,
        value: specEntry.specification,
        label: specEntry.specification,
        secondaryBadge: { text: "推荐规格", variant: "recommended" },
        badge: specEntry.is_external
          ? { text: "院外自备", variant: "external" }
          : { text: "院内", variant: "in-house" },
      });
    }
  }

  for (const spec of catalogSpecs) {
    if (options.length >= MAX_DROPDOWN_ITEMS) break;
    if (seenSpecs.has(spec)) continue;
    if (q && !normalizeSearchText(spec).includes(q)) continue;
    seenSpecs.add(spec);
    options.push({
      id: `spec-${spec}`,
      value: spec,
      label: spec,
    });
  }

  return options.slice(0, MAX_DROPDOWN_ITEMS);
}
