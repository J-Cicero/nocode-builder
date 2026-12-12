import React from 'react';

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch() {
    // Erreur capturée par ErrorBoundary : aucune stacktrace affichée à l'utilisateur.
  }

  handleReload = () => {
    if (typeof window !== 'undefined' && window.location) {
      window.location.reload();
    }
  };

  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="min-h-screen flex items-center justify-center bg-[#FAF6F0] px-6 py-12"
        >
          <div className="max-w-md w-full bg-white border border-gray-200 rounded-2xl p-8 text-center shadow-sm">
            <h1 className="text-xl font-bold text-[#1A0E0A] mb-3">
              Une erreur inattendue est survenue
            </h1>
            <p className="text-sm text-gray-600 mb-6">
              Cette page n&apos;a pas pu s&apos;afficher correctement. Vous pouvez la recharger pour reprendre votre travail.
            </p>
            <button
              type="button"
              onClick={this.handleReload}
              className="px-5 py-2.5 rounded-lg bg-[#C4622D] text-white font-semibold hover:bg-[#a94f20] transition-colors"
            >
              Recharger la page
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
