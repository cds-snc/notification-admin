import React from "react";

const DataRatesNoteInfoPane = ({ t, isActive }) => {
  const pane = t.infoPane4;

  return (
    <section
      id="data-rates-note"
      aria-labelledby="data-rates-note-title"
      hidden={!isActive}
    >
      <h2 id="data-rates-note-title" className="heading-small mt-0">
        {pane.title}
      </h2>
      <p>{pane.p1}</p>
    </section>
  );
};

export default DataRatesNoteInfoPane;
