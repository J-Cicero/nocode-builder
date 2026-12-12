import React from 'react';
import { Link } from 'react-router-dom';

export default function NotFoundPage() {
  return (
    <main className="min-h-screen flex items-center justify-center bg-[#FAF6F0] px-6 py-12">
      <div className="max-w-md w-full bg-white border border-gray-200 rounded-2xl p-8 text-center shadow-sm">
        <p className="text-sm font-semibold text-[#C4622D] mb-2">404</p>
        <h1 className="text-2xl font-bold text-[#1A0E0A] mb-3">
          Page introuvable
        </h1>
        <p className="text-sm text-gray-600 mb-6">
          La page que vous recherchez n&apos;existe pas ou a été déplacée.
        </p>
        <Link
          to="/"
          className="inline-block px-5 py-2.5 rounded-lg bg-[#C4622D] text-white font-semibold hover:bg-[#a94f20] transition-colors"
        >
          Retour à l&apos;accueil
        </Link>
      </div>
    </main>
  );
}
