export type AnatomyKind='adult'|'child';
export interface AnatomicalReference {
 paths:string[];
 labels:{fdi:number;x:number;y:number}[];
 zones:{fdi:number;points:[number,number][];center:[number,number]}[];
}
export function parseAnatomicalReference(kind:AnatomyKind,source:string):AnatomicalReference;
export function getAnatomicalReference(kind:AnatomyKind):AnatomicalReference;
