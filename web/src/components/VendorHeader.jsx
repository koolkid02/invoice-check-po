// White top bar with the product name. The API does not send the carrier's own name yet,
// so the header shows the product only.
export default function VendorHeader() {
  return (
    <header className="vendor-header">
      <div className="vendor-header__row">
        <div className="vendor-header__brand">
          <div className="vendor-header__mark" aria-hidden="true">
            F
          </div>
          <div>
            <div className="vendor-header__company">Freight invoice check</div>
            <div className="vendor-header__sub">Carrier invoice submission · amounts in USD</div>
          </div>
        </div>
      </div>
    </header>
  );
}
