import React from "react";

const DataRatesNoteInfoPane = ({ t, isActive }) => {
  const pane = t.infoPane4;

  return (
    <section id="data-rates-note" hidden={!isActive}>
      <p>{pane.p1}</p>
    </section>
  );
};

export default DataRatesNoteInfoPane;
