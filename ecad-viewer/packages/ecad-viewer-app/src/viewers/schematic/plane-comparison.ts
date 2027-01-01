/*
    Two revisions of a schematic as the plane shows them: for each view of the
    comparison the sheet instances it puts on the plane, where each one stands
    and how its items are coloured. `PlaneViewer.show_compared` draws them.

    The changes come per sheet file, so every instance of a file is coloured
    by the same ones, and a sheet of a file with none is muted whole. A sheet
    of one revision alone is coloured whole, whatever the changes name.

    All three views share one layout: a sheet stands in the same place in
    each, and the camera, which stays, shows the same place of it.
*/

import { BBox } from "../../base/math";
import type { EcadComparisonPresentation } from "../../ecad-viewer/document-comparison";
import {
    buildDocumentDiffIndex,
    type EcadDocumentDiffIndex,
} from "../../ecad-viewer/document-diff";
import { world_layout } from "../../ecad-viewer/net-tracking/geometry";
import type { NetInstancePage } from "../../ecad-viewer/net-tracking/net-graph";
import type { KicadSch } from "../../kicad";
import {
    build_diff_presentation,
    build_diff_side_presentation,
    build_one_sided_presentation,
    sum_identity_resolution,
    type EcadDiffPresentation,
    type EcadDiffResolutionDiagnostic,
    type EcadDiffResolutionSummary,
} from "../base/diff-presentation";
import type { PaintableDocument } from "../base/painter";
import { paper_box, plane_order, type PlaneSlot } from "./plane";

/** A sheet instance of a comparison, its place and its colouring. */
export interface ComparedSheet extends PlaneSlot<NetInstancePage> {
    diff: EcadDiffPresentation;
}

export interface PlaneComparison {
    views: Record<EcadComparisonPresentation, readonly ComparedSheet[]>;
    /** Changes whose item the files do not have, and the count of the others. */
    diagnostics: readonly EcadDiffResolutionDiagnostic[];
    resolution: EcadDiffResolutionSummary;
}

const NO_ITEMS: PaintableDocument = { *items() {} };

/** Where a page is in the hierarchy below the root, and the file there. */
const place_of = (page: NetInstancePage) =>
    [
        page.document.filename,
        ...(page.sheet_path ?? "").split("/").slice(2),
    ].join("/");

/**
 * The comparison's counterpart of each reference sheet: the sheet of the same
 * file at the same place in the hierarchy, else, for a sheet symbol placed
 * anew, the first one of that file still left. A sheet without one is gone.
 */
function counterparts(
    reference: readonly NetInstancePage[],
    comparison: readonly NetInstancePage[],
): Map<NetInstancePage, NetInstancePage> {
    const pairs = new Map<NetInstancePage, NetInstancePage>();
    const left = new Set(comparison);
    for (const key_of of [
        place_of,
        (page: NetInstancePage) => page.document.filename,
    ]) {
        for (const page of reference) {
            if (pairs.has(page)) continue;
            const other = [...left].find(
                (candidate) => key_of(candidate) === key_of(page),
            );
            if (!other) continue;
            pairs.set(page, other);
            left.delete(other);
        }
    }
    return pairs;
}

/**
 * The views of `comparison` against `reference`, the sheet instances of the
 * two revisions; `diffs` is what changed, by sheet file.
 */
export function compare_planes(
    reference: readonly NetInstancePage[],
    comparison: readonly NetInstancePage[],
    diffs: ReadonlyMap<string, EcadDocumentDiffIndex>,
): PlaneComparison {
    const before = plane_order(reference);
    const after = plane_order(comparison);
    const after_of = counterparts(before, after);
    const before_of = new Map(
        [...after_of].map(([page, other]) => [other, page]),
    );
    const gone = before.filter((page) => !after_of.has(page));

    // A place fits both revisions' paper.
    const offsets = world_layout([
        ...after.map((page) =>
            BBox.combine(
                [page, before_of.get(page)].flatMap((side) =>
                    side ? [paper_box(side.document)] : [],
                ),
            ),
        ),
        ...gone.map((page) => paper_box(page.document)),
    ]);
    const offset_of = new Map(
        [...after, ...gone].map((page, i) => [page, offsets[i]!]),
    );

    const document_of = (pages: readonly NetInstancePage[], file: string) =>
        pages.find((page) => page.document.filename === file)?.document ??
        NO_ITEMS;
    const merged = new Map(
        [...diffs].map(([file, diff]) => [
            file,
            build_diff_presentation(
                diff,
                document_of(before, file),
                document_of(after, file),
            ),
        ]),
    );
    const diff_of = (document: KicadSch) =>
        diffs.get(document.filename) ??
        buildDocumentDiffIndex({
            path: document.filename,
            docType: "sch",
            changes: [],
        });

    const sheet = (
        page: NetInstancePage,
        diff: EcadDiffPresentation,
    ): ComparedSheet => ({
        page,
        paper: paper_box(page.document),
        offset: offset_of.get(after_of.get(page) ?? page)!,
        diff,
    });
    /** `page` in a view of its own revision, `side`. */
    const own = (page: NetInstancePage, side: "reference" | "comparison") =>
        sheet(
            page,
            (after_of.has(page) || before_of.has(page)
                ? build_diff_side_presentation
                : build_one_sided_presentation)(
                diff_of(page.document),
                page.document,
                side,
            ),
        );

    const views = {
        reference: before.map((page) => own(page, "reference")),
        comparison: after.map((page) => own(page, "comparison")),
    };
    return {
        views: {
            ...views,
            composite: [
                ...views.comparison.map((own_view) => {
                    const { page } = own_view;
                    const other = before_of.get(page);
                    const diff = merged.get(page.document.filename);
                    if (!other || !diff) return own_view;
                    const contexts = [other, page].flatMap((side) =>
                        side.context
                            ? [[side.document, side.context] as const]
                            : [],
                    );
                    return sheet(page, {
                        ...diff,
                        schematicContexts: new Map(contexts),
                    });
                }),
                ...views.reference.filter(({ page }) => gone.includes(page)),
            ],
        },
        diagnostics: [...merged.values()].flatMap((diff) => diff.diagnostics),
        resolution: sum_identity_resolution(
            [...merged.values()].map((diff) => diff.resolution),
        ),
    };
}
