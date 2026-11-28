import React from 'react';

// Only NodeDeck authentication fields opt into account autofill explicitly.
// React 19 passes ref through props, preserving focus and selection callers.
export function AppInput({authentication = false, autoComplete, ...props}) {
 const policy = authentication ? {} : {'data-1p-ignore':'true', 'data-lpignore':'true', 'data-bwignore':'true'};
 return <input {...policy} {...props} autoComplete={authentication ? autoComplete : props.type === 'password' ? 'new-password' : 'off'}/>;
}

export function AppTextarea(props) {
 return <textarea data-1p-ignore="true" data-lpignore="true" data-bwignore="true" {...props} autoComplete="off"/>;
}
