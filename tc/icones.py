"""Ícones de linha (SVG inline, 24x24, cor do texto)."""

_P = {
    "logo": '<rect x="2.5" y="2.5" width="19" height="19" rx="6" fill="currentColor" stroke="none"/>'
            '<circle cx="9" cy="10" r="2.2" stroke="#fff"/><circle cx="15" cy="10" r="2.2" stroke="#fff"/>'
            '<path d="M7.5 15.5c1.2 1.3 2.8 2 4.5 2s3.3-.7 4.5-2" stroke="#fff"/>',
    "calendario": '<rect x="3" y="4.5" width="18" height="16" rx="3"/><path d="M3 9.5h18M8 2.5v4M16 2.5v4"/>',
    "tendencia": '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
    "lupa": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4-4"/>',
    "ideia": '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.3 1.1 2.2h5c0-.9.4-1.6 1.1-2.2A6 6 0 0 0 12 3z"/>',
    "brilho": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
    "post": '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><circle cx="9" cy="9" r="1.8"/><path d="M20.5 15l-4.5-4.5L4.5 20"/>',
    "story": '<rect x="6.5" y="2.5" width="11" height="19" rx="3"/><path d="M10 5.5h4"/>',
    "relogio": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "seta": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "voltar": '<path d="M19 12H5M11 6l-6 6 6 6"/>',
    "alerta": '<path d="M12 3.5l9 16H3z"/><path d="M12 10v4M12 16.8v.2"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "lapis": '<path d="M4 20h4L19.5 8.5a2.1 2.1 0 0 0-3-3L5 17v3z"/><path d="M14.5 7.5l3 3"/>',
    "refazer": '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4.5V11h-6.5"/>',
    "play": '<circle cx="12" cy="12" r="9"/><path d="M10 8.5v7l6-3.5z" fill="currentColor"/>',
    "externo": '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    "olho": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    "jornal": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M7.5 8.5h9M7.5 12h9M7.5 15.5h5"/>',
    "agente": '<circle cx="12" cy="8" r="3.5"/><path d="M5 20c.8-3.6 3.6-5.5 7-5.5s6.2 1.9 7 5.5"/>',
    "loja": '<path d="M4.5 10.5V20h15v-9.5"/><path d="M3 9.5 5 4h14l2 5.5a2.6 2.6 0 0 1-5 0 2.6 2.6 0 0 1-4 0 2.6 2.6 0 0 1-4 0'
            ' 2.6 2.6 0 0 1-5 0z"/><path d="M10 20v-5h4v5"/>',
    "instagram": '<rect x="3.5" y="3.5" width="17" height="17" rx="5"/><circle cx="12" cy="12" r="4"/>'
                 '<circle cx="17.2" cy="6.8" r=".8" fill="currentColor" stroke="none"/>',
    "mais": '<path d="M12 5v14M5 12h14"/>',
    "imagem": '<rect x="3.5" y="4.5" width="17" height="15" rx="3"/><circle cx="9" cy="10" r="1.8"/>'
              '<path d="m4 18 5-5 3.5 3.5L15 14l5 4.5"/>',
    "paleta": '<path d="M12 3.5a8.5 8.5 0 1 0 0 17c1.2 0 1.8-.9 1.4-1.9-.5-1.1.2-2.1 1.4-2.1h1.9a3.8 3.8 0 0 0 3.8-3.8'
              'C20.5 7.6 16.7 3.5 12 3.5z"/><circle cx="7.8" cy="11" r="1"/><circle cx="10.5" cy="7.5" r="1"/>'
              '<circle cx="15" cy="7.8" r="1"/>',
    "regra": '<path d="M12 3.5 4.5 6.5v5c0 4.4 3.1 7.9 7.5 9 4.4-1.1 7.5-4.6 7.5-9v-5z"/><path d="m9 12 2 2 4-4"/>',
}


def icone(nome: str, classe: str = "ic") -> str:
    return (f'<svg class="{classe}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_P[nome]}</svg>')
