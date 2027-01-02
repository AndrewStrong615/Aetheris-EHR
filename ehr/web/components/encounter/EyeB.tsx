// The small mark of an eye, in its colour: OD blue, OS violet, OU teal.
export const EyeB = ({ eye }: { eye: string }) => <span className={"eyeb " + eye.toLowerCase()} aria-label={eye === "OD" ? "right eye" : eye === "OS" ? "left eye" : "both eyes"}>{eye}</span>;
