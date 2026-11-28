import { escapeHtml as e } from '../../utils/format.js';

export function table(columns, rows, cell = (_, column, value) => e(value)) {
  return `<div class="table-scroll" tabindex="0"><table>
    <thead><tr>${columns.map(column =>
      `<th scope="col">${e(column.label)}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(row => `<tr>
      ${columns.map(column => `<td>${cell(row, column, row[column.key])}</td>`).join('')}</tr>`).join('')}</tbody>
  </table></div>`;
}
