import { Color, Polygon, Polyline } from "../../graphics";
import * as board_items from "../../kicad/board";
import {
    ViewLayer,
    ZONE_OUTLINES,
    virtual_layer_for,
    zone_fill_layer_for,
} from "./layers";
import { BoardItemPainter } from "./painter-base";

/** Width of the contour of a changed zone, in millimetres. */
const OUTLINE_WIDTH = 0.25;

/**
 * Strength of its fill, before the opacity the host gives the zones: at a fifth
 * of that the fill of one inner zone is seen, and the tracks under four planes.
 */
const DIFF_WASH = 0.3;

const is_outline_layer = (layer: ViewLayer) =>
    layer.name.endsWith(`:${ZONE_OUTLINES}`);

export class ZonePainter extends BoardItemPainter {
    classes = [board_items.Zone];

    layers_for(z: board_items.Zone): string[] {
        const layers = z.layers ?? [z.layer];

        if (layers.length && layers[0] == "F&B.Cu") {
            layers.shift();
            layers.push("F.Cu", "B.Cu");
        }

        const fills = layers.map(zone_fill_layer_for);
        return this.view_painter.diff_presentation
            ? [
                  ...layers.map((l) => virtual_layer_for(l, ZONE_OUTLINES)),
                  ...fills,
              ]
            : fills;
    }

    override diff_wash(layer: ViewLayer): number | undefined {
        return is_outline_layer(layer) ? undefined : DIFF_WASH;
    }

    paint(layer: ViewLayer, z: board_items.Zone) {
        if (is_outline_layer(layer)) {
            if (this.view_painter.paint_status !== "unchanged")
                this.#paint_outline(z, layer.color);
            return;
        }

        const emphasised = BoardItemPainter.is_interactive_layer(layer.name);

        if (!z.filled_polygons) {
            // A rule area has nothing but its outline to be selected by.
            if (emphasised) this.#paint_outline(z, layer.color);
            return;
        }

        for (const p of z.filled_polygons) {
            if (!layer.name.includes(p.layer) && !emphasised) {
                continue;
            }

            // Repainted above the dim pass, a fill keeps its copper colour;
            // the emphasis layer's own opacity keeps it translucent.
            const color = emphasised ? this.color_for(p.layer) : layer.color;

            // Triangulated in a worker at load: hand over the triangles
            // alone, without rebuilding the (large) point list.
            if (p.triangles && p.triangles_bbox) {
                this.gfx.polygon(
                    Polygon.from_triangles(
                        p.triangles,
                        p.triangles_bbox,
                        color,
                    ),
                );
                continue;
            }

            // FIXME paint the arc in the polygon
            this.gfx.polygon(new Polygon(p.points, color));
        }
    }

    #paint_outline(z: board_items.Zone, color: Color) {
        for (const { points } of z.polygons) {
            this.gfx.line(
                new Polyline([...points, points[0]!], OUTLINE_WIDTH, color),
            );
        }
    }
}
