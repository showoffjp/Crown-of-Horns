using System;

namespace SunderedCrown.Grid
{
    /// <summary>One logical tile on the battle/exploration map.</summary>
    [Serializable]
    public class GridCell
    {
        public readonly int x;
        public readonly int y;

        /// <summary>Can creatures stand here? (walls, water, chasms = false)</summary>
        public bool walkable = true;

        /// <summary>True when this cell is ordinary floor that something is standing
        /// on, rather than architecture.
        /// <para>
        /// <c>Interactable.Place</c> clears <see cref="walkable"/> so the party routes
        /// to an adjacent tile instead of walking into the thing — but the tile
        /// underneath an NPC is still floor. A renderer reading <see cref="walkable"/>
        /// alone builds a wall there, which put every NPC, chest and door in the game
        /// on top of a waist-high stone pillar.
        /// </para></summary>
        public bool occupiedByProp = false;

        /// <summary>Extra movement cost (difficult terrain = 2). Base cost is 1.</summary>
        public int moveCost = 1;

        /// <summary>The unit currently occupying this cell, if any. Null when empty.</summary>
        public object occupant; // typed as object to avoid a hard dependency cycle; cast to GridUnit at call sites.

        public bool IsFree => walkable && occupant == null;

        public GridCell(int x, int y)
        {
            this.x = x;
            this.y = y;
        }

        public override string ToString() => $"({x},{y})";
    }
}
