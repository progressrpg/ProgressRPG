import { createContext } from "react";

/** Whether the tutorial is on screen, so other automatic pop-ups can wait. */
export const TutorialOpenContext = createContext<boolean>(false);
