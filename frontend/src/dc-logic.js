import React from 'react';

/**
 * DCLogic — a thin React.Component base that reproduces the tiny runtime contract
 * the Atlas logic class was authored against:
 *   - this.refs : a plain object of element references (populated via setRef)
 *   - this.props / this.state / this.setState : standard React
 *   - renderVals() : returns the values the view binds to
 * The concrete component supplies view() (the JSX) and renderVals().
 */
export class DCLogic extends React.Component {
  constructor(props){
    super(props);
    this.refs = {};                 // own property shadows React's legacy string-ref map
    this._setRef = this._setRef.bind(this);
  }
  _setRef(key, el){ if (el) this.refs[key] = el; }
  render(){
    const rv = this.renderVals ? this.renderVals() : {};
    return this.view(rv, this._setRef);
  }
}
