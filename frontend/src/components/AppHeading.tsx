import { APP_TITLE } from "../appTitle";

/**
 * The signed-in chrome's heading: the browser tab's salad icon — the same favicon.svg asset, so
 * the two cannot drift apart — beside the app name, as the landing card's heading shows them.
 * The icon is decorative, so the heading's accessible name stays the bare title.
 */
export function AppHeading() {
  return (
    <div className="app-heading">
      <h1>
        <img className="app-icon" src="favicon.svg" alt="" /> {APP_TITLE}
      </h1>
    </div>
  );
}
