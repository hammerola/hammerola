"""Telling that two bodies share no space without a boolean between them."""

from . import checklib


class Outline:
    """A body as the boxes of its faces and a point on each of its shells."""

    def __init__(self, body):
        import numpy

        corners = numpy.array([checklib._face_box(face) for face in body.Faces()],
                              dtype=float).reshape(-1, 2, 3)
        self._low, self._high = corners[:, 0], corners[:, 1]
        self._solids = body.Solids()
        self._shells = [shell.Vertices()[:1] for shell in body.Shells()]
        self._classifiers = None

    def clear_of(self, other):
        """True when the two certainly share no space, False when only a
        boolean can tell.

        Where no two faces' boxes overlap, no two faces meet. Two solids whose
        faces do not meet share space only if one holds a whole shell of the
        other, and then it holds that shell's vertex too.
        """
        if not (self._solids and other._solids):
            return False
        few, many = sorted((self, other), key=lambda one: len(one._low))
        for low, high in zip(few._low, few._high):
            if ((low <= many._high) & (many._low <= high)).all(axis=1).any():
                return False
        return not (self._holds_a_shell(other) or other._holds_a_shell(self))

    def _holds_a_shell(self, other):
        """Whether a shell of `other` is in this body, or has no vertex to ask
        by."""
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_OUT

        low, high = self._low.min(axis=0), self._high.max(axis=0)
        for vertices in other._shells:
            if not vertices:
                return True
            point = vertices[0].toTuple()
            if ((point < low) | (point > high)).any():
                continue
            if self._classifiers is None:
                self._classifiers = [BRepClass3d_SolidClassifier(solid.wrapped)
                                     for solid in self._solids]
            for classifier in self._classifiers:
                classifier.Perform(gp_Pnt(*point), 1e-7)
                if classifier.State() != TopAbs_OUT:
                    return True
        return False
