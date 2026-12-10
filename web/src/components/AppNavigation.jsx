
import { NavLink } from "react-router-dom";

export default function AppNavigation() {
  return (
    <header className="app-nav">
      <div className="app-nav__inner">
        <div className="app-nav__brand">
          <span className="app-nav__mark">F</span>
          <span>Freight Operations</span>
        </div>

        <nav className="app-nav__links" aria-label="Main navigation">
          <NavLink
            to="/dashboard"
            className={({ isActive }) =>
              `app-nav__link ${isActive ? "app-nav__link--active" : ""}`
            }
          >
            Invoice Checks
          </NavLink>

          <NavLink
            to="/purchase-orders"
            className={({ isActive }) =>
              `app-nav__link ${isActive ? "app-nav__link--active" : ""}`
            }
          >
            Vendor & Orders
          </NavLink>
        </nav>
      </div>
    </header>
  );
}
