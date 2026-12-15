/// <reference types="next" />
/// <reference types="next/image-types/global" />

// Global types for browser APIs
declare global {
  interface Window {
    location: {
      pathname: string;
    };
  }

  interface JSON {
    stringify: (value: any) => string;
  }

  interface String {
    trim(): string;
  }

}

declare const JSON: {
  stringify: (value: any) => string;
  parse: (text: string, reviver?: (key: any, value: any) => any) => any;
};

interface Promise<T> {
  then<TResult>(onfulfilled?: (value: T) => TResult | PromiseLike<TResult>, onrejected?: (reason: any) => TResult | PromiseLike<TResult>): Promise<TResult>;
  catch(onrejected?: (reason: any) => any): Promise<T>;
}

interface PromiseLike<T> {
  then<TResult>(onfulfilled?: (value: T) => TResult | PromiseLike<TResult>, onrejected?: (reason: any) => TResult | PromiseLike<TResult>): PromiseLike<TResult>;
}