"""
bend_graph.py - Base Face Discovery & Directed Unfolding Spanning Tree
======================================================================
Builds the directed tree of flanges and bends for BFS unfolding:
  - Base Face Selection: Largest planar face -> Orientation -> User Override
  - Spanning tree traversal connecting child flanges across bend allowances
  - Prevents cycles or duplicate flange unfoldings
"""

import math
from dataclasses import dataclass, field
from typing import List, Dict, Tuple, Optional, Any, Set

from OCC.Core.gp import gp_Trsf, gp_Vec, gp_Ax1, gp_Pnt, gp_Dir

from cad.topology.face_classifier import ClassifiedFace, SurfaceType
from cad.topology.face_graph import FaceAdjacencyGraph, SharedEdgeInfo


@dataclass
class UnfoldNode:
    """A flange node in the directed unfolding tree."""
    face_index: int
    parent_index: Optional[int]
    bend_face_index: Optional[int]
    rotation_angle_rad: float
    shift_distance: float
    bend_axis_loc: Tuple[float, float, float]
    bend_axis_dir: Tuple[float, float, float]
    children: List["UnfoldNode"] = field(default_factory=list)


class BendGraph:
    """Constructs the directed unfolding tree from classified faces and adjacency."""

    def __init__(self, faces: List[ClassifiedFace], graph: FaceAdjacencyGraph, thickness: float = 2.0):
        self.faces = faces
        self.graph = graph
        self.thickness = thickness

    def discover_base_face(self, user_override_idx: Optional[int] = None) -> int:
        """
        Determines the optimal root/base face for unfolding:
          1. User override index (if valid and planar)
          2. Largest planar face on outer/neutral shell
          3. Orientation alignment (normal vector closest to +Z or -Z)
        """
        planar_indices = [f.index for f in self.faces if f.is_plane]

        if not planar_indices:
            raise ValueError("Cannot unfold shape: no planar faces found to serve as base face.")

        if user_override_idx is not None and user_override_idx in planar_indices:
            return user_override_idx

        # Score candidate base faces: area * orientation_bonus
        def _score_face(idx: int) -> float:
            f = self.faces[idx]
            base_score = f.area
            # Bonus for alignment with canonical Z axis
            if f.normal:
                z_alignment = abs(f.normal[2])
                base_score *= (1.0 + 0.15 * z_alignment)
            return base_score

        best_idx = max(planar_indices, key=_score_face)
        return best_idx

    def build_spanning_tree(self, root_face_idx: int) -> UnfoldNode:
        """
        Performs BFS spanning tree traversal from root_face_idx to all connected planar flanges.
        """
        root_node = UnfoldNode(
            face_index=root_face_idx,
            parent_index=None,
            bend_face_index=None,
            rotation_angle_rad=0.0,
            shift_distance=0.0,
            bend_axis_loc=(0.0, 0.0, 0.0),
            bend_axis_dir=(0.0, 0.0, 1.0),
        )

        visited: Set[int] = {root_face_idx}
        queue: List[Tuple[UnfoldNode, int]] = [(root_node, root_face_idx)]

        # Map to find nodes quickly
        node_map: Dict[int, UnfoldNode] = {root_face_idx: root_node}

        while queue:
            curr_node, curr_face_idx = queue.pop(0)

            # Look at neighbors of curr_face_idx
            for neighbor_idx in self.graph.neighbors(curr_face_idx):
                neighbor_face = self.faces[neighbor_idx]

                # Direct planar neighbor (sharp bend / fold)
                if neighbor_face.is_plane and neighbor_idx not in visited:
                    edge_info = self.graph.get_shared_edge(curr_face_idx, neighbor_idx)
                    if edge_info and edge_info.is_straight:
                        visited.add(neighbor_idx)
                        child_node = UnfoldNode(
                            face_index=neighbor_idx,
                            parent_index=curr_face_idx,
                            bend_face_index=None,
                            rotation_angle_rad=0.0,  # Determined during unfolding
                            shift_distance=0.0,
                            bend_axis_loc=edge_info.midpoint,
                            bend_axis_dir=edge_info.direction,
                        )
                        curr_node.children.append(child_node)
                        node_map[neighbor_idx] = child_node
                        queue.append((child_node, neighbor_idx))

                # Cylindrical bend connecting to another planar flange
                elif neighbor_face.is_cylinder and neighbor_idx not in visited:
                    # Find planar neighbors of this bend cylinder other than curr_face_idx
                    bend_neighbors = self.graph.neighbors(neighbor_idx)
                    for bn in bend_neighbors:
                        if bn != curr_face_idx and self.faces[bn].is_plane and bn not in visited:
                            visited.add(bn)
                            visited.add(neighbor_idx)

                            edge_info = self.graph.get_shared_edge(curr_face_idx, neighbor_idx)
                            axis_loc = edge_info.midpoint if edge_info else (0.0, 0.0, 0.0)
                            axis_dir = edge_info.direction if edge_info else (0.0, 0.0, 1.0)

                            child_node = UnfoldNode(
                                face_index=bn,
                                parent_index=curr_face_idx,
                                bend_face_index=neighbor_idx,
                                rotation_angle_rad=0.0,
                                shift_distance=0.0,
                                bend_axis_loc=axis_loc,
                                bend_axis_dir=axis_dir,
                            )
                            curr_node.children.append(child_node)
                            node_map[bn] = child_node
                            queue.append((child_node, bn))

        return root_node
