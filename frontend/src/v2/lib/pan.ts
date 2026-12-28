/** The 4th letter of a PAN says what its holder is; H is a Hindu undivided family. */
export const isHufPan = (pan: string) => pan.charAt(3).toUpperCase() === "H";
