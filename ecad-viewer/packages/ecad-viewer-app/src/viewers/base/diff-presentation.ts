import { Color } from "../../base/color";
import { Footprint } from "../../kicad/board";
import type {
    EcadDocumentDiffIndex,
    EcadIndexedChange,
} from "../../ecad-viewer/document-diff";
import type { EcadOverlayPrimitive } from "./overlay-scene";
import type { PaintableDocument } from "./painter";
import type { SchematicInstanceContext } from "../../kicad/schematic";

export type EcadDiffPaintStatus =
    | "unchanged"
    | "added"
    | "removed"
    | "modified"
    | "conflict";

export type EcadDiffResolutionReason =
    /** The change carried no native source id, so nothing could be resolved. */
    | "missing-source-id"
    /** The source id resolved against neither parsed revision. */
    | "item-not-found"
    /** More than one paint item in the scene claims this source id. */
    | "source-id-ambiguous"
    /** Two changes resolve to the same side+source id; the first is discarded. */
    | "duplicate-change-target"
    /**
     * The item resolved but the painted scene yielded no bounds for it, so the
     * caller-supplied bbox survives. This is the case the older diagnostics
     * could not see: hydration abandons a target with a bare `continue`.
     */
    | "paint-bounds-not-found";

export type EcadDiffResolutionDiagnostic = {
    changeId: string;
    sourceId?: string;
    side: "reference" | "comparison";
    reason: EcadDiffResolutionReason;
    /** Paint items claiming this source id (ambiguity and bounds failures). */
    matchCount?: number;
    /** KiCad type name of the change, for grouping failures by object kind. */
    typeName?: string;
};

/**
 * Per-comparison resolution counters. Prism normally resolves painted bounds;
 * `targetsNonFocusable` records identities that could not produce a safe
 * camera target. Native callers may still use strict supplied bboxes.
 */
export type EcadDiffResolutionSummary = {
    changes: number;
    sourceResolved: number;
    ambiguousSourceIds: number;
    duplicateChangeTargets: number;
    targets: number;
    targetsWithPaintedBounds: number;
    targetsUsingProvidedBounds: number;
    targetsNonFocusable: number;
    visuals: number;
    visualsWithPaintedBounds: number;
    visualsUsingProvidedBounds: number;
    visualsNonFocusable: number;
};

/** Counters and diagnostics produced once the comparison scene has painted. */
export type EcadDiffBoundsResolution = {
    diagnostics: EcadDiffResolutionDiagnostic[];
    targets: number;
    targetsWithPaintedBounds: number;
    targetsUsingProvidedBounds: number;
    targetsNonFocusable: number;
    visuals: number;
    visualsWithPaintedBounds: number;
    visualsUsingProvidedBounds: number;
    visualsNonFocusable: number;
};

export function merge_bounds_resolution(
    summary: EcadDiffResolutionSummary,
    bounds: EcadDiffBoundsResolution,
): EcadDiffResolutionSummary {
    return {
        ...summary,
        targets: bounds.targets,
        targetsWithPaintedBounds: bounds.targetsWithPaintedBounds,
        targetsUsingProvidedBounds: bounds.targetsUsingProvidedBounds,
        targetsNonFocusable: bounds.targetsNonFocusable,
        visuals: bounds.visuals,
        visualsWithPaintedBounds: bounds.visualsWithPaintedBounds,
        visualsUsingProvidedBounds: bounds.visualsUsingProvidedBounds,
        visualsNonFocusable: bounds.visualsNonFocusable,
    };
}

export type EcadDiffPresentation = {
    signature: string;
    /** The document the changes are of, as the diff names it. */
    path: string;
    /**
     * Run every painted item through {@link apply_diff_color}: unchanged
     * geometry subdues to translucent monochrome, changed geometry keeps its
     * status hue. The retained composite scene sets this, so a review reads as
     * "what changed" at rest, before anything is selected.
     */
    colorizeChanges: boolean;
    statusByItem: ReadonlyMap<object, EcadDiffPaintStatus>;
    itemsBySourceId: ReadonlyMap<string, readonly object[]>;
    itemsBySideAndSourceId: ReadonlyMap<string, readonly object[]>;
    referenceItems: readonly object[];
    diagnostics: readonly EcadDiffResolutionDiagnostic[];
    /** Counters from identity resolution; bounds counters are added on paint. */
    resolution: EcadDiffResolutionSummary;
    /** Instance views for schematic documents participating in this scene. */
    schematicContexts?: ReadonlyMap<object, SchematicInstanceContext>;
};

/** The identity counters of several documents' presentations as one. */
export function sum_identity_resolution(
    summaries: readonly EcadDiffResolutionSummary[],
): EcadDiffResolutionSummary {
    const sum = (
        key:
            | "changes"
            | "sourceResolved"
            | "ambiguousSourceIds"
            | "duplicateChangeTargets",
    ) => summaries.reduce((total, summary) => total + summary[key], 0);
    return {
        ...UNPAINTED_RESOLUTION,
        changes: sum("changes"),
        sourceResolved: sum("sourceResolved"),
        ambiguousSourceIds: sum("ambiguousSourceIds"),
        duplicateChangeTargets: sum("duplicateChangeTargets"),
    };
}

/** What a summary counts only once the scene has painted (`merge_bounds_resolution`). */
const UNPAINTED_RESOLUTION = {
    targets: 0,
    targetsWithPaintedBounds: 0,
    targetsUsingProvidedBounds: 0,
    targetsNonFocusable: 0,
    visuals: 0,
    visualsWithPaintedBounds: 0,
    visualsUsingProvidedBounds: 0,
    visualsNonFocusable: 0,
};

/** A change as a selection names it: its item, the revision that has it, its status. */
export type EcadDiffMark = {
    /** The document it is in: two sheet files may hold items of one id. */
    path: string;
    sourceId: string;
    sourceSide: "reference" | "comparison";
    category: Exclude<EcadDiffPaintStatus, "unchanged">;
};

/**
 * The items of a change in one pane's scene, none where that pane's revision
 * lacks them. A side pane indexes its own revision's objects under its own
 * side key, so a modified track resolves on both panes even though the change
 * itself names only one side.
 */
export function diff_items(
    presentation: EcadDiffPresentation,
    mark: Omit<EcadDiffMark, "category">,
): readonly object[] {
    if (mark.path !== presentation.path) return [];
    return (
        presentation.itemsBySideAndSourceId.get(
            `${mark.sourceSide}:${mark.sourceId}`,
        ) ??
        presentation.itemsBySourceId.get(mark.sourceId) ??
        []
    );
}

type SourceIndex = Map<string, object[]>;

type PaintItemIndex = {
    bySourceId: SourceIndex;
    rootByItem: ReadonlyMap<object, object>;
};

/** What a changed item is drawn in, and the outline of a selected one. */
export const DIFF_STATUS_COLORS = {
    added: "#2a9d5c",
    removed: "#d1495b",
    modified: "#e08a00",
    conflict: "#D76BFF",
} as const;

const STATUS_COLORS = {
    added: Color.from_css(DIFF_STATUS_COLORS.added),
    removed: Color.from_css(DIFF_STATUS_COLORS.removed),
    modified: Color.from_css(DIFF_STATUS_COLORS.modified),
    conflict: Color.from_css(DIFF_STATUS_COLORS.conflict),
};

export function diff_status_color(
    status: Exclude<EcadDiffPaintStatus, "unchanged">,
): Color {
    return STATUS_COLORS[status];
}

/**
 * Selection is its own channel, in its own colour.
 *
 * Status colour answers "what happened here"; this answers "this is the thing
 * you are reviewing". Collapsing them into one mark means the extent of a
 * selected net cannot be seen without also re-reading its status on every
 * segment, and a reviewer tracing a route loses it the moment it crosses an
 * object of a different status.
 */
export const DIFF_SELECTION_COLOR = "#4CA6FF";

export const DIFF_CONTEXT_STYLE = {
    /** Wider and solid, so the status outline reads as sitting inside it. */
    strokeWidth: 3,
    padding: 5,
    opacity: 0.55,
} as const;

export const DIFF_LEADER_STYLE = {
    dash: [5, 4],
    strokeWidth: 1,
    opacity: 0.75,
} as const;

/** The shape of a prepared target this module needs, and nothing more. */
export type DiffContextVisual = {
    category: EcadDiffPaintStatus | "conflict";
    routing: boolean;
    bounds: [number, number, number, number];
    overlayLines: Array<Array<[number, number]>>;
};

/**
 * Context marks are emitted as overlay primitives directly.
 *
 * They used to be described by a private shape that the caller then mapped onto
 * an overlay primitive, which meant the anchor and the screen-space sizing —
 * both decisions about how these marks are drawn — lived a file away from the
 * code that decides everything else about them.
 *
 * Both live in screen space so a route's halo keeps its weight at any zoom;
 * a polyline carries its own world coordinates, so its anchor is the origin.
 */
const WORLD_ORIGIN = { kind: "world", x: 0, y: 0 } as const;

function bounds_centre(
    bounds: [number, number, number, number],
): [number, number] {
    return [bounds[0] + bounds[2] / 2, bounds[1] + bounds[3] / 2];
}

/**
 * Dashed ties from a removal's largest piece to each of its other pieces.
 *
 * A connector and the pins and wires that went with it are one act, and drawing
 * the tie between them is what makes a removal legible in the composite scene
 * without a second pane. The largest piece is the origin because it is the
 * object the reviewer recognises — the connector body, not one of its pads.
 *
 * Altium instead draws these out to whatever survived on the other side of the
 * connection. That needs the surviving endpoints, which the document diff does
 * not carry, so it is not attempted here rather than guessed at.
 */
export function removal_leaders(
    targetId: string,
    visuals: readonly DiffContextVisual[],
): EcadOverlayPrimitive[] {
    const removed = visuals.filter((visual) => visual.category === "removed");
    if (removed.length < 2) return [];

    const area = (bounds: [number, number, number, number]) =>
        Math.abs(bounds[2] * bounds[3]);
    const origin = removed.reduce((largest, visual) =>
        area(visual.bounds) > area(largest.bounds) ? visual : largest,
    );
    const from = bounds_centre(origin.bounds);

    return removed
        .filter((visual) => visual !== origin)
        .map((visual, index) => ({
            kind: "polyline" as const,
            id: `context:${targetId}:leader:${index}`,
            anchor: WORLD_ORIGIN,
            sizing: "screen" as const,
            points: [from, bounds_centre(visual.bounds)],
            stroke: DIFF_STATUS_COLORS.removed,
            opacity: DIFF_LEADER_STYLE.opacity,
            strokeWidth: DIFF_LEADER_STYLE.strokeWidth,
            dash: [...DIFF_LEADER_STYLE.dash],
        }));
}

/**
 * The selection's own extent: a solid halo over everything the target covers,
 * so how far a net or part reaches is legible without reading each segment's
 * status. A route is traced along its own shape, because that says more than a
 * box around everything it happens to pass through.
 */
export function diff_context_primitives(
    targetId: string,
    visuals: readonly DiffContextVisual[],
): EcadOverlayPrimitive[] {
    const routing_lines = visuals.flatMap((visual) =>
        visual.routing ? visual.overlayLines : [],
    );

    const primitives: EcadOverlayPrimitive[] = routing_lines.length
        ? routing_lines.map((points, index) => ({
              kind: "polyline" as const,
              id: `context:${targetId}:line:${index}`,
              anchor: WORLD_ORIGIN,
              sizing: "screen" as const,
              points,
              stroke: DIFF_SELECTION_COLOR,
              opacity: DIFF_CONTEXT_STYLE.opacity,
              strokeWidth: DIFF_CONTEXT_STYLE.strokeWidth,
              fitAdaptiveStroke: true,
          }))
        : visuals.map((visual, index) => ({
              kind: "bbox" as const,
              id: `context:${targetId}:bbox:${index}`,
              anchor: { kind: "bbox" as const, bounds: visual.bounds },
              sizing: "screen" as const,
              stroke: DIFF_SELECTION_COLOR,
              opacity: DIFF_CONTEXT_STYLE.opacity,
              strokeWidth: DIFF_CONTEXT_STYLE.strokeWidth,
              padding: DIFF_CONTEXT_STYLE.padding,
          }));

    return [...primitives, ...removal_leaders(targetId, visuals)];
}

export function source_id_of(item: unknown): string | undefined {
    if (!item || typeof item !== "object") return undefined;
    if ("uuid" in item && typeof item.uuid === "string" && item.uuid) {
        return item.uuid;
    }
    if ("tstamp" in item && typeof item.tstamp === "string" && item.tstamp) {
        return item.tstamp;
    }
    return undefined;
}

function add_index(map: SourceIndex, id: string, item: object): void {
    const values = map.get(id) ?? [];
    values.push(item);
    map.set(id, values);
}

/**
 * Index top-level paint items and nested item containers. Footprints expose
 * pads/graphics through items(). Schematic symbols normally expose only the
 * pins for their active unit through items(), but the native file still owns
 * UUID-bearing pin instances for every unit. Those identities remain valid
 * diff targets when a library pin set changes, so walk the complete `pins`
 * collection too. `rootByItem` is the top-level owner of each: some dependent
 * items (notably schematic PinInstance) are yielded by both their owning symbol
 * and document.items(), and the first visit, the recursive one, records the
 * owner that can be painted on its own.
 */
function build_paint_item_index(document: PaintableDocument): PaintItemIndex {
    const index: SourceIndex = new Map();
    const visited = new Set<object>();
    const root_by_item = new Map<object, object>();

    const visit = (item: unknown, root: object) => {
        if (!item || typeof item !== "object" || visited.has(item)) return;
        visited.add(item);
        root_by_item.set(item, root);
        const id = source_id_of(item);
        if (id) add_index(index, id, item);

        if (
            "items" in item &&
            typeof (item as { items?: unknown }).items === "function"
        ) {
            for (const child of (
                item as { items(): Iterable<unknown> }
            ).items()) {
                visit(child, root);
            }
        }

        if ("pins" in item && Array.isArray(item.pins)) {
            for (const pin of item.pins) {
                visit(pin, root);
            }
        }
    };

    for (const item of document.items()) {
        if (!item || typeof item !== "object") continue;
        visit(item, item);
    }
    return {
        bySourceId: index,
        rootByItem: root_by_item,
    };
}

export function index_paint_items(document: PaintableDocument): SourceIndex {
    return build_paint_item_index(document).bySourceId;
}

function status_for(change: EcadIndexedChange): EcadDiffPaintStatus {
    return change.category;
}

/**
 * What a change of `item` colours and marks in its own revision: of a footprint
 * the one text or line that changed, of a symbol, which paints with its pins and
 * texts as a whole, the symbol.
 */
function presented_item(
    item: object,
    { rootByItem }: PaintItemIndex,
): object {
    const root = rootByItem.get(item) ?? item;
    return root instanceof Footprint ? item : root;
}

function first_item(
    index: SourceIndex,
    source_id?: string,
): object | undefined {
    return source_id ? index.get(source_id)?.[0] : undefined;
}

/**
 * Resolve native diff identities against both parsed revisions once. The
 * comparison document remains authoritative; reference items are retained
 * only for removals whose parent is not itself removed.
 */
export function build_diff_presentation(
    diff: EcadDocumentDiffIndex,
    reference: PaintableDocument,
    comparison: PaintableDocument,
): EcadDiffPresentation {
    const reference_item_index = build_paint_item_index(reference);
    const comparison_item_index = build_paint_item_index(comparison);
    const status_by_item = new Map<object, EcadDiffPaintStatus>();
    const items_by_source_id = new Map<string, readonly object[]>();
    const items_by_side_and_source_id = new Map<string, readonly object[]>();
    const reference_items: object[] = [];
    const retained_reference_items = new Set<object>();
    const diagnostics: EcadDiffResolutionDiagnostic[] = [];
    const reference_change_ids = new Set(
        diff.changes
            .filter((entry) => entry.sourceSide === "reference")
            .map((entry) => entry.id),
    );

    let source_resolved = 0;
    let ambiguous_source_ids = 0;
    let duplicate_change_targets = 0;

    for (const entry of diff.changes) {
        const side = entry.sourceSide;
        if (!entry.sourceId) {
            diagnostics.push({
                changeId: entry.id,
                side,
                reason: "missing-source-id",
                typeName: entry.change.typeName,
            });
            continue;
        }
        const paint_item_index =
            side === "reference" ? reference_item_index : comparison_item_index;
        const index = paint_item_index.bySourceId;
        const matches = index.get(entry.sourceId) ?? [];
        const item = first_item(index, entry.sourceId);
        if (!item) {
            diagnostics.push({
                changeId: entry.id,
                sourceId: entry.sourceId,
                side,
                reason: "item-not-found",
                typeName: entry.change.typeName,
            });
            continue;
        }
        source_resolved += 1;
        // Taking `[0]` of a multi-match is a silent coin flip today. Count it
        // before deciding whether disambiguation belongs in the digest.
        if (matches.length > 1) {
            ambiguous_source_ids += 1;
            diagnostics.push({
                changeId: entry.id,
                sourceId: entry.sourceId,
                side,
                reason: "source-id-ambiguous",
                matchCount: matches.length,
                typeName: entry.change.typeName,
            });
        }
        // The index below is keyed by side+source id and assigned, not
        // appended: a second change on the same identity destroys the first
        // resolution outright. Behaviour is left as-is for this measurement
        // pass; only the frequency is recorded.
        if (items_by_side_and_source_id.has(`${side}:${entry.sourceId}`)) {
            duplicate_change_targets += 1;
            diagnostics.push({
                changeId: entry.id,
                sourceId: entry.sourceId,
                side,
                reason: "duplicate-change-target",
                typeName: entry.change.typeName,
            });
        }

        // A removed item of a footprint is retained without the footprint, which
        // the comparison document paints where it still stands; the board's
        // painter puts it in its own footprint's frame (`paint_listed`).
        const presentation_item = presented_item(item, paint_item_index);
        if (
            entry.sourceSide === "reference" &&
            (entry.change.retainReference ||
                !entry.parentId ||
                !reference_change_ids.has(entry.parentId)) &&
            !retained_reference_items.has(presentation_item)
        ) {
            retained_reference_items.add(presentation_item);
            reference_items.push(presentation_item);
        }
        status_by_item.set(item, status_for(entry));
        status_by_item.set(presentation_item, status_for(entry));
        items_by_source_id.set(entry.sourceId, [presentation_item]);
        items_by_side_and_source_id.set(
            `${entry.sourceSide}:${entry.sourceId}`,
            [presentation_item],
        );
    }

    const signature = JSON.stringify({
        path: diff.document.path,
        docType: diff.document.docType,
        changes: diff.changes.map((entry) => [
            entry.id,
            entry.category,
            entry.sourceId,
        ]),
    });

    return {
        signature,
        path: diff.document.path,
        colorizeChanges: true,
        statusByItem: status_by_item,
        itemsBySourceId: items_by_source_id,
        itemsBySideAndSourceId: items_by_side_and_source_id,
        referenceItems: reference_items,
        diagnostics,
        resolution: {
            changes: diff.changes.length,
            sourceResolved: source_resolved,
            ambiguousSourceIds: ambiguous_source_ids,
            duplicateChangeTargets: duplicate_change_targets,
            ...UNPAINTED_RESOLUTION,
        },
    };
}

/**
 * Retained scene for one revision shown on its own: the base pane of Side by
 * Side, or either half of Old/New.
 *
 * These panes cannot reuse the composite scene. A change carries exactly one
 * `sourceSide` — `removed` resolves into the reference document, `added` and
 * `modified` into the comparison document — so the composite scene's index
 * holds, for a modified track, only the *comparison* revision's object. Paint
 * the base pane with it and every modification there reads as unchanged.
 *
 * So resolve every change against this one document's own items instead. A
 * modified object is found on both sides and is coloured on both. An added
 * object has no base-side item and a removed object has no compare-side item;
 * those simply do not resolve here, which is correct — the pane is showing a
 * revision in which the object does not exist.
 *
 * `referenceItems` is empty by construction: retaining removed geometry over
 * the live document is a composite affordance. Here the other pane already
 * shows it.
 */
export function build_diff_side_presentation(
    diff: EcadDocumentDiffIndex,
    document: PaintableDocument,
    side: "reference" | "comparison",
): EcadDiffPresentation {
    const item_index = build_paint_item_index(document);
    const status_by_item = new Map<object, EcadDiffPaintStatus>();
    const items_by_source_id = new Map<string, readonly object[]>();
    const items_by_side_and_source_id = new Map<string, readonly object[]>();
    let source_resolved = 0;

    for (const entry of diff.changes) {
        if (!entry.sourceId) continue;
        const item = first_item(item_index.bySourceId, entry.sourceId);
        // Absent on this side. Not a diagnostic: an added object is *expected*
        // to be missing from the base revision.
        if (!item) continue;
        source_resolved += 1;
        const presentation_item = presented_item(item, item_index);
        status_by_item.set(item, status_for(entry));
        status_by_item.set(presentation_item, status_for(entry));
        items_by_source_id.set(entry.sourceId, [presentation_item]);
        items_by_side_and_source_id.set(`${side}:${entry.sourceId}`, [
            presentation_item,
        ]);
    }

    return {
        signature: `${JSON.stringify({
            path: diff.document.path,
            docType: diff.document.docType,
            changes: diff.changes.map((entry) => [
                entry.id,
                entry.category,
                entry.sourceId,
            ]),
        })}:${side}`,
        path: diff.document.path,
        colorizeChanges: true,
        statusByItem: status_by_item,
        itemsBySourceId: items_by_source_id,
        itemsBySideAndSourceId: items_by_side_and_source_id,
        referenceItems: [],
        diagnostics: [],
        resolution: {
            changes: diff.changes.length,
            sourceResolved: source_resolved,
            ambiguousSourceIds: 0,
            duplicateChangeTargets: 0,
            ...UNPAINTED_RESOLUTION,
        },
    };
}

/**
 * A document only one revision has, a sheet added or removed whole: every item
 * of it has changed, listed in the diff or not.
 */
export function build_one_sided_presentation(
    diff: EcadDocumentDiffIndex,
    document: PaintableDocument,
    side: "reference" | "comparison",
): EcadDiffPresentation {
    const status = side === "reference" ? "removed" : "added";
    return {
        ...build_diff_side_presentation(diff, document, side),
        statusByItem: new Map(
            [...document.items()].map((item) => [item as object, status]),
        ),
    };
}

/**
 * Alternate scene used while one comparison target is selected. Emptying the
 * status map subdues *everything*, changed geometry included, so the selected
 * item is the only coloured thing on screen. A board replays it into its
 * selection layer over the retained scene; a schematic sheet, which paints
 * fast enough to be painted again, keeps its `marks` coloured in place.
 */
export function build_diff_focus_presentation(
    presentation: EcadDiffPresentation,
    marks: readonly EcadDiffMark[] = [],
): EcadDiffPresentation {
    const status_by_item = new Map(
        marks.flatMap((mark) =>
            diff_items(presentation, mark).map(
                (item) => [item, mark.category] as const,
            ),
        ),
    );
    const marked = marks.map((mark) => `${mark.sourceSide}:${mark.sourceId}`);
    return {
        ...presentation,
        signature: `${presentation.signature}:focus:${marked.join()}`,
        colorizeChanges: true,
        statusByItem: status_by_item,
    };
}

/**
 * Comparison paint transform: a changed item in its status colour, whatever
 * its layer is drawn in, everything else a faint grey. `wash` is the alpha of an
 * area other things are seen through: the text of a changed symbol on its body,
 * the tracks in a changed plane.
 */
export function apply_diff_color(
    color: Color,
    status: EcadDiffPaintStatus,
    wash?: number,
): Color {
    // Faint by its alpha alone, so that it fades into any page, a white sheet
    // or a board's grey one, and what lies over a changed track of an inner
    // layer, pours and tracks of the layers above, veils it little.
    if (status === "unchanged")
        return color.grayscale.with_alpha(color.a * 0.34);
    const status_color = diff_status_color(status);
    if (wash) return status_color.with_alpha(color.a * wash);
    return status_color.with_alpha(Math.max(color.a, 0.72));
}
