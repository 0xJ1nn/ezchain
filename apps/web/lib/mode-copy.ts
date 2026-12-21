// SPDX-License-Identifier: AGPL-3.0-or-later
// One mode statement for UI copy. Paper and live are two first-class modes of the
// same pipeline; live is off by default and the owner gates switching it on. Never
// claim live is built or enabled when it is not.

export const MODE_STATEMENT =
	"Paper and live are two first-class modes of one pipeline. Live is off by default: the owner signs the live gate record for this build and switches live on. The live executor is shipped inert in this release, so no live order is executed.";

export const MODE_SHORT =
	"Paper and live are first-class modes; live is off by default and owner-gated.";

export const PAPER_ACTION_NOTE =
	"Paper order · no keys in the browser. Live is a first-class mode, off by default, and needs the owner's signed gate record and an explicit switch-on.";
