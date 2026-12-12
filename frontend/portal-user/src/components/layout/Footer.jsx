import React from 'react';
import { Link } from 'react-router-dom';

export default function Footer() {
  const currentYear = new Date().getFullYear();

  return (
    <footer className="bg-gray-900 text-white">
      <div className="max-w-7xl mx-auto px-4 py-12">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-8 mb-8">
          <div>
            <h3 className="text-lg font-bold mb-4">E-noCode</h3>
            <p className="text-gray-400 text-sm">
              Créez des applications sans code en quelques minutes.
            </p>
          </div>

          <div>
            <h4 className="text-sm font-bold mb-4 text-gray-200">Navigation</h4>
            <ul className="space-y-2 text-sm">
              <li>
                <Link to="/" className="text-gray-400 hover:text-white transition">
                  Accueil
                </Link>
              </li>
              <li>
                <Link to="/templates" className="text-gray-400 hover:text-white transition">
                  Modèles
                </Link>
              </li>
            </ul>
          </div>

          <div>
            <h4 className="text-sm font-bold mb-4 text-gray-200">Compte</h4>
            <ul className="space-y-2 text-sm">
              <li>
                <Link to="/login" className="text-gray-400 hover:text-white transition">
                  Connexion
                </Link>
              </li>
              <li>
                <Link to="/auth/signup" className="text-gray-400 hover:text-white transition">
                  Inscription
                </Link>
              </li>
            </ul>
          </div>
        </div>

        <hr className="border-gray-800 mb-8" />

        <div className="flex flex-col md:flex-row items-center justify-between">
          <p className="text-gray-500 text-sm">
            © {currentYear} E-noCode. Tous droits réservés.
          </p>
        </div>
      </div>
    </footer>
  );
}
